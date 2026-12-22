"""Service layer separating FastAPI HTTP transport from CPI retrieval and workflow logic."""

from __future__ import annotations

import math
from typing import Any, Literal, Optional

from neo4j import Driver
from sqlalchemy import func, select
from sqlalchemy.engine import Engine

from backend.database import (
    CPIObservation,
    Classification,
    Dataset,
    Geography,
    Sector,
    TimePeriod,
    check_db_connection,
    get_session_factory,
)
from backend.evidence import EvidenceBundle, EvidenceRecord, QueryPlan, SystemStatus
from backend.graph import check_neo4j_connection
from backend.llm_client import check_ollama_status
from backend.retrieval import (
    MEASURE_METADATA,
    compare_cpi_periods,
    get_cpi_by_category,
    get_cpi_by_geography,
    get_cpi_by_sector,
    get_cpi_trend,
)
from backend.schemas import (
    ClarificationPayload,
    CompareResponse,
    EvidencePayload,
    HealthResponse,
    InterpretationSummary,
    MetadataResponse,
    ObservationListItem,
    PaginatedCPIResponse,
    QueryRequest,
    QueryResponse,
    SourceSummary,
    TrendPoint,
    TrendsResponse,
)
from backend.validation import validate_evidence
from backend.workflow import CPIWorkflowRunner


def _safe_user_error(status: SystemStatus) -> Optional[str]:
    if status == SystemStatus.TOOL_ERROR:
        return "We're temporarily unable to retrieve the requested statistics. Please try again."
    if status == SystemStatus.INVALID_RESULT:
        return "The retrieved observations could not be verified consistently."
    return None


class CPIService:
    """Application service coordinating workflow execution, filtering, trends, comparisons, and health."""

    def __init__(self, pg_engine: Engine, neo4j_driver: Driver | None = None) -> None:
        self.pg_engine = pg_engine
        self.neo4j_driver = neo4j_driver
        self.runner = CPIWorkflowRunner(pg_engine=pg_engine, neo4j_driver=neo4j_driver, max_retries=1)

    def handle_query(self, request_id: str, payload: QueryRequest) -> QueryResponse:
        """Execute the 5-role workflow for a natural-language question."""
        state = self.runner.run(
            question=payload.question,
            extraction_mode=payload.extraction_mode,
            clarification_context=payload.clarification_context,
        )
        status: SystemStatus = state["status"]
        req = state.get("requirements")
        sem = state.get("semantic_context")
        bundle: EvidenceBundle | None = state.get("evidence_bundle")

        records = bundle.records if bundle else []
        source_files = sorted({r.source_file for r in records if r.source_file})
        release_statuses = sorted({r.release_status_display for r in records if r.release_status_display})
        obs_ids = [r.observation_id for r in records]

        analysis = bundle.analysis if bundle else None

        # Build user-friendly interpretation without exposing internal engine names
        geo_label = (
            analysis.geography
            if analysis and analysis.geography
            else (sem.geography_label if sem and sem.geography_label else (req.geography if req else None))
        )
        cat_label = sem.classification_label if sem and sem.classification_label else (req.category if req else None)
        sec_label = (
            analysis.sector
            if analysis and analysis.sector
            else (
                records[0].sector
                if records
                else (sem.sector_id.title() if sem and sem.sector_id else (req.sector if req else None))
            )
        )
        meas_label = analysis.measure if analysis and analysis.measure else (sem.measure_label if sem and sem.measure_label else None)
        meas_unit = analysis.unit if analysis and analysis.unit else (sem.measure_unit if sem and sem.measure_unit else None)

        preserved: dict[str, Any] = {}
        if sem and sem.geography_id:
            preserved["geography"] = sem.geography_label or sem.geography_id
        if sem and sem.sector_id:
            preserved["sector"] = sem.sector_id.title()
        if sem and sem.classification_id:
            preserved["category"] = sem.classification_id
        if sem and sem.measure_id:
            preserved["measure"] = sem.measure_id
        if sem and sem.period_id:
            preserved["period"] = sem.period_id

        # Sanitize warnings so internal Neo4j/Postgres details are never shown to ordinary UI users
        user_warnings = [
            w for w in (bundle.warnings if bundle else [])
            if "Neo4j" not in w and "PostgreSQL" not in w
        ]

        return QueryResponse(
            request_id=request_id,
            status=status,
            answer=state.get("final_answer", ""),
            interpretation=InterpretationSummary(
                geography=geo_label,
                sector=sec_label,
                category=cat_label,
                classification_code=sem.classification_id if sem else None,
                period=(analysis.period_range if analysis and analysis.period_range else (sem.period_id if sem else (req.period if req else None))),
                measure=meas_label,
                unit=meas_unit,
                operation=req.operation if req else "SINGLE_LOOKUP",
                question_intent=req.question_intent if req else None,
            ),
            evidence=EvidencePayload(
                records=records,
                comparisons=bundle.comparisons if bundle else [],
                missing_targets=bundle.missing_targets if bundle else [],
                partial_comparison=bundle.partial_comparison if bundle else False,
                warnings=user_warnings,
                structured_rows=bundle.structured_rows if bundle else [],
                structured_summary_title=bundle.structured_summary_title if bundle else None,
                external_sources=bundle.external_sources if bundle else [],
                hybrid_web=bundle.hybrid_web if bundle else None,
            ),
            source=SourceSummary(
                source_files=source_files,
                release_statuses=release_statuses,
                observation_ids=obs_ids,
            ),
            clarification=ClarificationPayload(
                required=(status == SystemStatus.NEEDS_CLARIFICATION),
                question=state.get("clarification_question"),
                options=state.get("clarification_options", []),
                preserved_context=preserved,
            ),
            analysis=analysis,
            error=_safe_user_error(status),
        )

    def explore_observations(
        self,
        request_id: str,
        *,
        geography_code: Optional[str] = None,
        sector_code: Optional[str] = None,
        classification_code: Optional[str] = None,
        hierarchy_level: Optional[str] = None,
        period_code: Optional[str] = None,
        start_period: Optional[str] = None,
        end_period: Optional[str] = None,
        search: Optional[str] = None,
        sort_by: Literal["period", "geography", "sector", "category", "index_value", "inflation_rate"] = "period",
        sort_order: Literal["asc", "desc"] = "desc",
        page: int = 1,
        page_size: int = 25,
    ) -> PaginatedCPIResponse:
        """Query paginated, sorted, and filtered CPI observations."""
        sort_col_map = {
            "period": TimePeriod.period_code,
            "geography": Geography.official_name,
            "sector": Sector.official_name,
            "category": Classification.official_label,
            "index_value": CPIObservation.index_value,
            "inflation_rate": CPIObservation.inflation_rate,
        }
        sort_col = sort_col_map[sort_by]
        order_expr = sort_col.asc() if sort_order == "asc" else sort_col.desc()

        with get_session_factory(self.pg_engine)() as session:
            base_stmt = (
                select(CPIObservation, Geography, Sector, Classification, TimePeriod)
                .join(Geography, CPIObservation.geography_id == Geography.geography_id)
                .join(Sector, CPIObservation.sector_id == Sector.sector_id)
                .join(Classification, CPIObservation.classification_id == Classification.classification_id)
                .join(TimePeriod, CPIObservation.period_id == TimePeriod.period_id)
            )
            if geography_code:
                base_stmt = base_stmt.where(Geography.geography_code == geography_code)
            if sector_code:
                base_stmt = base_stmt.where(Sector.sector_code == sector_code)
            if classification_code:
                base_stmt = base_stmt.where(Classification.canonical_code == classification_code)
            if hierarchy_level:
                base_stmt = base_stmt.where(Classification.hierarchy_level == hierarchy_level)
            if period_code:
                base_stmt = base_stmt.where(TimePeriod.period_code == period_code)
            if start_period:
                base_stmt = base_stmt.where(TimePeriod.period_code >= start_period)
            if end_period:
                base_stmt = base_stmt.where(TimePeriod.period_code <= end_period)
            if search and search.strip():
                pat = f"%{search.strip()}%"
                base_stmt = base_stmt.where(
                    Classification.official_label.ilike(pat) | Classification.canonical_code.ilike(pat)
                )

            total = int(
                session.scalar(select(func.count()).select_from(base_stmt.subquery())) or 0
            )
            total_pages = max(1, math.ceil(total / page_size))
            offset = (page - 1) * page_size

            rows = session.execute(
                base_stmt.order_by(order_expr, Classification.canonical_code.asc()).offset(offset).limit(page_size)
            ).all()

            items = [
                ObservationListItem(
                    observation_id=obs.observation_id,
                    geography=geo.official_name,
                    geography_code=geo.geography_code,
                    sector=sec.official_name,
                    sector_code=sec.sector_code,
                    category=cls.official_label,
                    classification_code=cls.canonical_code,
                    hierarchy_level=cls.hierarchy_level,
                    period=per.period_code,
                    month_name=per.month_name,
                    year=int(per.year),
                    index_value=float(obs.index_value) if obs.index_value is not None else None,
                    inflation_rate=float(obs.inflation_rate) if obs.inflation_rate is not None else None,
                    release_status=(
                        obs.reference_release_status
                        if obs.reference_release_status != "unknown"
                        else obs.source_release_status
                    ),
                    source_file=obs.source_filename,
                )
                for obs, geo, sec, cls, per in rows
            ]

        return PaginatedCPIResponse(
            request_id=request_id,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
            items=items,
        )

    def get_trends(
        self,
        request_id: str,
        *,
        geography_code: str = "ALL_INDIA",
        sector_code: str = "COMBINED",
        classification_code: str = "CPI_GENERAL",
        measure_id: Literal["INDEX_VALUE", "INFLATION_RATE", "BOTH"] = "INFLATION_RATE",
        start_period: Optional[str] = None,
        end_period: Optional[str] = None,
    ) -> TrendsResponse:
        """Retrieve chronological CPI trend points with explicit unit metadata."""
        idx_res = get_cpi_trend(
            self.pg_engine,
            geography_code=geography_code,
            classification_code=classification_code,
            sector_code=sector_code,
            measure_id="INDEX_VALUE",
            start_period=start_period,
            end_period=end_period,
        )
        inf_res = get_cpi_trend(
            self.pg_engine,
            geography_code=geography_code,
            classification_code=classification_code,
            sector_code=sector_code,
            measure_id="INFLATION_RATE",
            start_period=start_period,
            end_period=end_period,
        )

        inf_by_period = {r.period: r for r in inf_res.records}
        points: list[TrendPoint] = []
        for idx_rec in idx_res.records:
            inf_rec = inf_by_period.get(idx_rec.period)
            points.append(
                TrendPoint(
                    period=idx_rec.period,
                    month_name=idx_rec.month_name,
                    year=idx_rec.year,
                    index_value=idx_rec.value if measure_id in ("INDEX_VALUE", "BOTH") else None,
                    inflation_rate=(inf_rec.value if inf_rec else None) if measure_id in ("INFLATION_RATE", "BOTH") else None,
                    release_status=idx_rec.release_status_display,
                    source_file=idx_rec.source_file,
                    observation_id=idx_rec.observation_id,
                )
            )

        first = idx_res.records[0] if idx_res.records else None
        unit_str = (
            "index (2024=100) & percent (dual axis)"
            if measure_id == "BOTH"
            else MEASURE_METADATA[measure_id]["unit"]
        )
        return TrendsResponse(
            request_id=request_id,
            geography=first.geography if first else geography_code,
            geography_code=geography_code,
            sector=first.sector if first else sector_code,
            sector_code=sector_code,
            category=first.category if first else classification_code,
            classification_code=classification_code,
            measure_id=measure_id,
            unit=unit_str,
            period_range=[points[0].period, points[-1].period] if points else [],
            source_files=sorted({p.source_file for p in points}),
            points=points,
        )

    def compare(
        self,
        request_id: str,
        *,
        compare_by: Literal["period", "geography", "sector", "category"],
        targets: list[str],
        geography_code: str = "ALL_INDIA",
        sector_code: str = "COMBINED",
        classification_code: str = "CPI_GENERAL",
        period_code: str = "2026-10",
        measure_id: Literal["INDEX_VALUE", "INFLATION_RATE"] = "INFLATION_RATE",
    ) -> CompareResponse:
        """Compare CPI across periods, geographies, sectors, or categories with partial-result detection."""
        if compare_by == "period":
            op = "PERIOD_COMPARISON"
            fn = "compare_cpi_periods"
            res = compare_cpi_periods(
                self.pg_engine,
                geography_code=geography_code,
                classification_code=classification_code,
                sector_code=sector_code,
                measure_id=measure_id,
                period_codes=targets,
            )
            filters = {
                "geography_code": geography_code,
                "classification_code": classification_code,
                "sector_code": sector_code,
                "period_codes": targets,
            }
        elif compare_by == "geography":
            op = "GEOGRAPHY_COMPARISON"
            fn = "get_cpi_by_geography"
            res = get_cpi_by_geography(
                self.pg_engine,
                classification_code=classification_code,
                period_code=period_code,
                sector_code=sector_code,
                measure_id=measure_id,
                geography_codes=targets,
            )
            filters = {
                "classification_code": classification_code,
                "period_code": period_code,
                "sector_code": sector_code,
                "geography_codes": targets,
            }
        elif compare_by == "sector":
            op = "SECTOR_COMPARISON"
            fn = "get_cpi_by_sector"
            res = get_cpi_by_sector(
                self.pg_engine,
                geography_code=geography_code,
                classification_code=classification_code,
                period_code=period_code,
                measure_id=measure_id,
                sector_codes=targets,
            )
            filters = {
                "geography_code": geography_code,
                "classification_code": classification_code,
                "period_code": period_code,
                "sector_codes": targets,
            }
        else:
            op = "CATEGORY_COMPARISON"
            fn = "get_cpi_by_category"
            res = get_cpi_by_category(
                self.pg_engine,
                geography_code=geography_code,
                period_code=period_code,
                sector_code=sector_code,
                measure_id=measure_id,
                classification_codes=targets,
            )
            filters = {
                "geography_code": geography_code,
                "period_code": period_code,
                "sector_code": sector_code,
                "classification_codes": targets,
            }

        plan = QueryPlan(function_name=fn, operation=op, measure_id=measure_id, filters=filters)
        bundle = validate_evidence(plan, res, requested_measure=measure_id)

        # Preserve order of missing targets even if 0 records matched
        present_keys = {
            r.period if compare_by == "period"
            else r.geography_code if compare_by == "geography"
            else r.sector_code if compare_by == "sector"
            else r.classification_code
            for r in bundle.records
        }
        missing = [t for t in targets if t not in present_keys]

        return CompareResponse(
            request_id=request_id,
            compare_by=compare_by,
            measure_id=measure_id,
            measure_label=MEASURE_METADATA[measure_id]["label"],
            unit=MEASURE_METADATA[measure_id]["unit"],
            records=bundle.records,
            comparisons=bundle.comparisons,
            missing_targets=missing,
            partial_comparison=len(missing) > 0,
            source_files=sorted({r.source_file for r in bundle.records}),
        )

    def get_metadata(self, request_id: str) -> MetadataResponse:
        """Return available dimensions, periods, datasets, and counts from the live database."""
        with get_session_factory(self.pg_engine)() as session:
            total_obs = int(session.scalar(select(func.count()).select_from(CPIObservation)) or 0)
            geos = [
                {
                    "geography_code": g.geography_code,
                    "official_name": g.official_name,
                    "geography_type": g.geography_type,
                }
                for g in session.scalars(select(Geography).order_by(Geography.geography_code))
            ]
            sectors = [
                {"sector_code": s.sector_code, "official_name": s.official_name}
                for s in session.scalars(select(Sector).order_by(Sector.sector_code))
            ]
            periods = [
                {
                    "period_code": p.period_code,
                    "month_name": p.month_name,
                    "year": int(p.year),
                    "month_num": int(p.month_num),
                }
                for p in session.scalars(select(TimePeriod).order_by(TimePeriod.period_code))
            ]
            categories = [
                {
                    "canonical_code": c.canonical_code,
                    "official_label": c.official_label,
                    "hierarchy_level": c.hierarchy_level,
                    "division": c.division,
                }
                for c in session.scalars(select(Classification).order_by(Classification.canonical_code))
            ]
            datasets = [
                {
                    "dataset_code": d.dataset_code,
                    "source_filename": d.source_filename,
                    "description": d.description,
                    "base_year": int(d.base_year),
                    "publisher": d.publisher,
                    "row_count": int(d.row_count),
                }
                for d in session.scalars(select(Dataset).order_by(Dataset.source_filename))
            ]

        period_codes = [p["period_code"] for p in periods]
        return MetadataResponse(
            request_id=request_id,
            base_year=2024,
            total_observations=total_obs,
            latest_period=period_codes[-1] if period_codes else None,
            period_range=[period_codes[0], period_codes[-1]] if period_codes else [],
            geographies=geos,
            sectors=sectors,
            categories=categories,
            measures=[
                {"measure_id": k, "official_label": v["label"], "unit": v["unit"]}
                for k, v in MEASURE_METADATA.items()
            ],
            periods=periods,
            datasets=datasets,
        )

    def get_health(self, request_id: str) -> HealthResponse:
        """Check PostgreSQL, optional Neo4j, and optional Ollama availability distinctly."""
        pg_ok, pg_status = check_db_connection(self.pg_engine)
        neo_ok, neo_status = (
            check_neo4j_connection(self.neo4j_driver) if self.neo4j_driver is not None else check_neo4j_connection()
        )
        llm_status = check_ollama_status()

        if not pg_ok:
            overall: Literal["healthy", "degraded", "unhealthy"] = "unhealthy"
        elif not neo_ok or not llm_status.get("available"):
            overall = "degraded"
        else:
            overall = "healthy"

        return HealthResponse(
            request_id=request_id,
            status=overall,
            backend="ok",
            postgres={"available": pg_ok, "status": pg_status},
            neo4j={"available": neo_ok, "status": neo_status},
            llm=llm_status,
        )
