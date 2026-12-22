"""Layer C approved, parameterized SQL retrieval functions over PostgreSQL."""

from __future__ import annotations

import logging
from typing import Any, Callable, Optional

import yaml
from sqlalchemy import func, or_, select
from sqlalchemy.engine import Engine

from backend.config import PROJECT_ROOT

from backend.database import (
    CPIObservation,
    Classification,
    DataLineage,
    Dataset,
    Geography,
    Sector,
    TimePeriod,
    get_session_factory,
)
from backend.evidence import EvidenceRecord, MeasureId

logger = logging.getLogger("cpi_intelligence.retrieval")

MEASURE_METADATA: dict[MeasureId, dict[str, str]] = {
    "INDEX_VALUE": {"label": "CPI Index Value", "unit": "index (2024=100)"},
    "INFLATION_RATE": {"label": "CPI Inflation Rate", "unit": "percent"},
}


class RetrievalResult:
    """Raw container returned by retrieval functions prior to evidence validation."""

    def __init__(
        self,
        records: list[EvidenceRecord] | None = None,
        expected_targets: list[str] | None = None,
        metadata_result: dict[str, Any] | None = None,
        tool_error: Optional[str] = None,
        function_name: str = "",
    ) -> None:
        self.records = records or []
        self.expected_targets = expected_targets or []
        self.metadata_result = metadata_result
        self.tool_error = tool_error
        self.function_name = function_name


def _row_to_evidence(
    obs: CPIObservation,
    geo: Geography,
    sec: Sector,
    cls: Classification,
    per: TimePeriod,
    ds: Dataset,
    measure_id: MeasureId,
    lineage_ref: Optional[str],
) -> EvidenceRecord:
    raw_val = obs.index_value if measure_id == "INDEX_VALUE" else obs.inflation_rate
    val: Optional[float] = float(raw_val) if raw_val is not None else None
    meta = MEASURE_METADATA[measure_id]

    if obs.reference_release_status != "unknown":
        release_display = obs.reference_release_status
    else:
        release_display = obs.source_release_status

    return EvidenceRecord(
        observation_id=obs.observation_id,
        postgres_id=int(obs.id),
        indicator=obs.indicator_code,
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
        measure=meta["label"],
        measure_id=measure_id,
        value=val,
        unit=meta["unit"],
        dataset_code=ds.dataset_code,
        source_file=obs.source_filename,
        source_record_ref=lineage_ref or f"{obs.source_filename}#id={obs.id}",
        source_release_status=obs.source_release_status,
        reference_release_status=obs.reference_release_status,
        release_status_display=release_display,
        imputation=obs.imputation,
    )


def _execute_observation_query(
    engine: Engine,
    measure_id: MeasureId,
    geography_codes: list[str] | None = None,
    sector_codes: list[str] | None = None,
    classification_codes: list[str] | None = None,
    period_codes: list[str] | None = None,
    start_period: str | None = None,
    end_period: str | None = None,
    hierarchy_level: str | None = None,
    hierarchy_levels: list[str] | None = None,
    allow_prefix_fallback: bool = False,
    function_name: str = "",
    expected_targets: list[str] | None = None,
) -> RetrievalResult:
    """Execute a parameterized SQLAlchemy query returning EvidenceRecord items."""
    try:
        with get_session_factory(engine)() as session:
            stmt = (
                select(CPIObservation, Geography, Sector, Classification, TimePeriod, Dataset)
                .join(Geography, CPIObservation.geography_id == Geography.geography_id)
                .join(Sector, CPIObservation.sector_id == Sector.sector_id)
                .join(Classification, CPIObservation.classification_id == Classification.classification_id)
                .join(TimePeriod, CPIObservation.period_id == TimePeriod.period_id)
                .join(Dataset, CPIObservation.dataset_id == Dataset.dataset_id)
            )
            if geography_codes:
                stmt = stmt.where(Geography.geography_code.in_(geography_codes))
            if sector_codes:
                stmt = stmt.where(Sector.sector_code.in_(sector_codes))
            if classification_codes:
                if allow_prefix_fallback:
                    conds = [Classification.canonical_code.in_(classification_codes)]
                    for c in classification_codes:
                        conds.append(Classification.canonical_code.like(f"{c}.%"))
                    stmt = stmt.where(or_(*conds))
                else:
                    stmt = stmt.where(Classification.canonical_code.in_(classification_codes))
            if period_codes:
                stmt = stmt.where(TimePeriod.period_code.in_(period_codes))
            if start_period:
                stmt = stmt.where(TimePeriod.period_code >= start_period)
            if end_period:
                stmt = stmt.where(TimePeriod.period_code <= end_period)
            if hierarchy_level:
                stmt = stmt.where(Classification.hierarchy_level == hierarchy_level)
            if hierarchy_levels:
                stmt = stmt.where(Classification.hierarchy_level.in_(hierarchy_levels))

            stmt = stmt.order_by(
                TimePeriod.period_code.asc(),
                Geography.geography_code.asc(),
                Sector.sector_code.asc(),
                Classification.canonical_code.asc(),
            )
            rows = session.execute(stmt).all()

            obs_ids = [r[0].observation_id for r in rows]
            lineage_map: dict[str, str] = {}
            if obs_ids:
                lin_rows = session.execute(
                    select(
                        DataLineage.observation_id,
                        DataLineage.source_filename,
                        DataLineage.source_row_number,
                    ).where(
                        DataLineage.observation_id.in_(obs_ids),
                        DataLineage.is_primary_record.is_(True),
                    )
                ).all()
                for oid, fname, rownum in lin_rows:
                    lineage_map[str(oid)] = f"{fname}:row={rownum}"

            records = [
                _row_to_evidence(obs, geo, sec, cls, per, ds, measure_id, lineage_map.get(obs.observation_id))
                for obs, geo, sec, cls, per, ds in rows
            ]
            return RetrievalResult(
                records=records,
                expected_targets=expected_targets or [],
                function_name=function_name,
            )
    except Exception as exc:
        logger.error("Retrieval tool error in %s: %s", function_name, type(exc).__name__)
        return RetrievalResult(
            tool_error=f"Database retrieval failed ({type(exc).__name__}).",
            function_name=function_name,
        )


def get_cpi_observation(
    engine: Engine,
    *,
    geography_code: str,
    classification_code: str,
    period_code: str,
    measure_id: MeasureId,
    sector_code: str | None = None,
) -> RetrievalResult:
    """Retrieve single-period CPI observation(s) for exact filters."""
    return _execute_observation_query(
        engine=engine,
        measure_id=measure_id,
        geography_codes=[geography_code],
        sector_codes=[sector_code] if sector_code else None,
        classification_codes=[classification_code],
        period_codes=[period_code],
        function_name="get_cpi_observation",
    )


def get_cpi_by_geography(
    engine: Engine,
    *,
    classification_code: str,
    period_code: str,
    sector_code: str,
    measure_id: MeasureId,
    geography_codes: list[str] | None = None,
) -> RetrievalResult:
    """Retrieve CPI observations across geographies for a given period, sector, and category."""
    return _execute_observation_query(
        engine=engine,
        measure_id=measure_id,
        geography_codes=geography_codes,
        sector_codes=[sector_code],
        classification_codes=[classification_code],
        period_codes=[period_code],
        function_name="get_cpi_by_geography",
        expected_targets=geography_codes or [],
    )


def get_cpi_by_category(
    engine: Engine,
    *,
    geography_code: str,
    period_code: str,
    sector_code: str,
    measure_id: MeasureId,
    classification_codes: list[str] | None = None,
    hierarchy_level: str | None = None,
) -> RetrievalResult:
    """Retrieve CPI observations across categories for a geography, sector, and period."""
    return _execute_observation_query(
        engine=engine,
        measure_id=measure_id,
        geography_codes=[geography_code],
        sector_codes=[sector_code],
        classification_codes=classification_codes,
        period_codes=[period_code],
        hierarchy_level=hierarchy_level,
        function_name="get_cpi_by_category",
        expected_targets=classification_codes or [],
    )


def get_cpi_by_sector(
    engine: Engine,
    *,
    geography_code: str,
    classification_code: str,
    period_code: str,
    measure_id: MeasureId,
    sector_codes: list[str] | None = None,
) -> RetrievalResult:
    """Retrieve CPI observations across sectors (Combined, Rural, Urban)."""
    return _execute_observation_query(
        engine=engine,
        measure_id=measure_id,
        geography_codes=[geography_code],
        sector_codes=sector_codes,
        classification_codes=[classification_code],
        period_codes=[period_code],
        function_name="get_cpi_by_sector",
        expected_targets=sector_codes or [],
    )


def get_historical_cpi(
    engine: Engine,
    *,
    geography_code: str,
    classification_code: str,
    sector_code: str,
    measure_id: MeasureId,
    start_period: str | None = None,
    end_period: str | None = None,
) -> RetrievalResult:
    """Retrieve chronological CPI records within an optional start/end period window."""
    return _execute_observation_query(
        engine=engine,
        measure_id=measure_id,
        geography_codes=[geography_code],
        sector_codes=[sector_code],
        classification_codes=[classification_code],
        start_period=start_period,
        end_period=end_period,
        function_name="get_historical_cpi",
    )


def compare_cpi_periods(
    engine: Engine,
    *,
    geography_code: str,
    classification_code: str,
    sector_code: str,
    measure_id: MeasureId,
    period_codes: list[str],
) -> RetrievalResult:
    """Retrieve CPI observations for explicit comparison periods."""
    return _execute_observation_query(
        engine=engine,
        measure_id=measure_id,
        geography_codes=[geography_code],
        sector_codes=[sector_code],
        classification_codes=[classification_code],
        period_codes=period_codes,
        function_name="compare_cpi_periods",
        expected_targets=period_codes,
    )


def get_cpi_trend(
    engine: Engine,
    *,
    geography_code: str,
    classification_code: str,
    sector_code: str,
    measure_id: MeasureId,
    start_period: str | None = None,
    end_period: str | None = None,
) -> RetrievalResult:
    """Retrieve time-series CPI trend observations ordered chronologically."""
    return _execute_observation_query(
        engine=engine,
        measure_id=measure_id,
        geography_codes=[geography_code],
        sector_codes=[sector_code],
        classification_codes=[classification_code],
        start_period=start_period,
        end_period=end_period,
        function_name="get_cpi_trend",
    )


def get_available_periods(
    engine: Engine,
    *,
    geography_code: str | None = None,
    classification_code: str | None = None,
    sector_code: str | None = None,
) -> RetrievalResult:
    """List available reference periods matching optional geography/sector/category filters."""
    try:
        with get_session_factory(engine)() as session:
            stmt = (
                select(TimePeriod.period_code, TimePeriod.month_name, TimePeriod.year)
                .join(CPIObservation, CPIObservation.period_id == TimePeriod.period_id)
                .join(Geography, CPIObservation.geography_id == Geography.geography_id)
                .join(Sector, CPIObservation.sector_id == Sector.sector_id)
                .join(Classification, CPIObservation.classification_id == Classification.classification_id)
                .distinct()
                .order_by(TimePeriod.period_code.asc())
            )
            if geography_code:
                stmt = stmt.where(Geography.geography_code == geography_code)
            if sector_code:
                stmt = stmt.where(Sector.sector_code == sector_code)
            if classification_code:
                stmt = stmt.where(Classification.canonical_code == classification_code)
            rows = session.execute(stmt).all()
            periods = [{"period_code": r[0], "month_name": r[1], "year": int(r[2])} for r in rows]
            return RetrievalResult(
                metadata_result={"periods": periods},
                function_name="get_available_periods",
            )
    except Exception as exc:
        logger.error("Retrieval tool error in get_available_periods: %s", type(exc).__name__)
        return RetrievalResult(
            tool_error=f"Database retrieval failed ({type(exc).__name__}).",
            function_name="get_available_periods",
        )


def get_available_categories(
    engine: Engine,
    *,
    geography_code: str | None = None,
    sector_code: str | None = None,
    hierarchy_level: str | None = None,
) -> RetrievalResult:
    """List available official classifications matching optional filters."""
    try:
        with get_session_factory(engine)() as session:
            stmt = (
                select(
                    Classification.canonical_code,
                    Classification.official_label,
                    Classification.hierarchy_level,
                    Classification.division,
                )
                .join(CPIObservation, CPIObservation.classification_id == Classification.classification_id)
                .join(Geography, CPIObservation.geography_id == Geography.geography_id)
                .join(Sector, CPIObservation.sector_id == Sector.sector_id)
                .distinct()
                .order_by(Classification.canonical_code.asc())
            )
            if geography_code:
                stmt = stmt.where(Geography.geography_code == geography_code)
            if sector_code:
                stmt = stmt.where(Sector.sector_code == sector_code)
            if hierarchy_level:
                stmt = stmt.where(Classification.hierarchy_level == hierarchy_level)
            rows = session.execute(stmt).all()
            categories = [
                {
                    "canonical_code": r[0],
                    "official_label": r[1],
                    "hierarchy_level": r[2],
                    "division": r[3],
                }
                for r in rows
            ]
            return RetrievalResult(
                metadata_result={"categories": categories},
                function_name="get_available_categories",
            )
    except Exception as exc:
        logger.error("Retrieval tool error in get_available_categories: %s", type(exc).__name__)
        return RetrievalResult(
            tool_error=f"Database retrieval failed ({type(exc).__name__}).",
            function_name="get_available_categories",
        )


def get_paired_cpi_series(
    engine: Engine,
    *,
    geography_code: str | None = None,
    geography_codes: list[str] | None = None,
    classification_codes: list[str],
    sector_codes: list[str],
    measure_id: MeasureId,
    start_period: str | None = None,
    end_period: str | None = None,
    allow_prefix_fallback: bool = False,
) -> RetrievalResult:
    """Retrieve paired time-series CPI observations across categories, geographies, and/or sectors."""
    geos = geography_codes or ([geography_code] if geography_code else None)
    return _execute_observation_query(
        engine=engine,
        measure_id=measure_id,
        geography_codes=geos,
        sector_codes=sector_codes,
        classification_codes=classification_codes,
        start_period=start_period,
        end_period=end_period,
        allow_prefix_fallback=allow_prefix_fallback,
        function_name="get_paired_cpi_series",
        expected_targets=classification_codes if len(classification_codes) > 1 else sector_codes,
    )


def get_category_panel_series(
    engine: Engine,
    *,
    geography_code: str,
    sector_code: str,
    measure_id: MeasureId,
    hierarchy_levels: list[str] | None = None,
    start_period: str | None = None,
    end_period: str | None = None,
) -> RetrievalResult:
    """Retrieve panel series across multiple official CPI classification levels for association analysis."""
    levels = hierarchy_levels or ["headline", "division", "group", "class"]
    return _execute_observation_query(
        engine=engine,
        measure_id=measure_id,
        geography_codes=[geography_code],
        sector_codes=[sector_code],
        hierarchy_levels=levels,
        start_period=start_period,
        end_period=end_period,
        function_name="get_category_panel_series",
    )


APPROVED_RETRIEVAL_FUNCTIONS: dict[str, Callable[..., RetrievalResult]] = {
    "get_cpi_observation": get_cpi_observation,
    "get_cpi_by_geography": get_cpi_by_geography,
    "get_cpi_by_category": get_cpi_by_category,
    "get_cpi_by_sector": get_cpi_by_sector,
    "get_historical_cpi": get_historical_cpi,
    "compare_cpi_periods": compare_cpi_periods,
    "get_cpi_trend": get_cpi_trend,
    "get_available_periods": get_available_periods,
    "get_available_categories": get_available_categories,
}

def _load_division_weights_2024(sector_code: str = "COMBINED") -> dict[str, float]:
    """Load official MoSPI Base Year 2024=100 All India weights by division code and sector."""
    path = PROJECT_ROOT / "ontology" / "cpi_weights_2024.yaml"
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    key_map = {
        "COMBINED": "weight_pct",
        "RURAL": "rural_weight_pct",
        "URBAN": "urban_weight_pct",
    }
    w_key = key_map.get(sector_code.upper(), "weight_pct")
    return {
        str(d["code"]): float(d.get(w_key, d["weight_pct"]))
        for d in data.get("division_weights", [])
        if "code" in d
    }


def _build_lineage_map(session: Any, obs_ids: list[str]) -> dict[str, str]:
    """Fetch primary data lineage references for observation IDs."""
    if not obs_ids:
        return {}
    lin_rows = session.execute(
        select(
            DataLineage.observation_id,
            DataLineage.source_filename,
            DataLineage.source_row_number,
        ).where(
            DataLineage.observation_id.in_(obs_ids),
            DataLineage.is_primary_record.is_(True),
        )
    ).all()
    return {str(oid): f"{fname}:row={rownum}" for oid, fname, rownum in lin_rows}


def get_items_by_threshold(
    engine: Engine,
    *,
    geography_code: str,
    sector_code: str,
    period_code: str,
    measure_id: MeasureId,
    threshold_value: float,
    threshold_op: str = "gt",
    division_code_prefix: str | None = None,
    hierarchy_level: str = "item",
) -> RetrievalResult:
    """Retrieve leaf-level CPI items or classes satisfying a numeric value threshold."""
    try:
        with get_session_factory(engine)() as session:
            val_col = CPIObservation.index_value if measure_id == "INDEX_VALUE" else CPIObservation.inflation_rate
            stmt = (
                select(CPIObservation, Geography, Sector, Classification, TimePeriod, Dataset)
                .join(Geography, CPIObservation.geography_id == Geography.geography_id)
                .join(Sector, CPIObservation.sector_id == Sector.sector_id)
                .join(Classification, CPIObservation.classification_id == Classification.classification_id)
                .join(TimePeriod, CPIObservation.period_id == TimePeriod.period_id)
                .join(Dataset, CPIObservation.dataset_id == Dataset.dataset_id)
                .where(
                    Geography.geography_code == geography_code,
                    Sector.sector_code == sector_code,
                    TimePeriod.period_code == period_code,
                    Classification.hierarchy_level == hierarchy_level,
                    val_col.is_not(None),
                )
            )
            if division_code_prefix and division_code_prefix != "CPI_GENERAL":
                stmt = stmt.where(Classification.canonical_code.like(f"{division_code_prefix}.%"))
            if threshold_op == "gt":
                stmt = stmt.where(val_col > threshold_value)
            elif threshold_op == "gte":
                stmt = stmt.where(val_col >= threshold_value)
            elif threshold_op == "lt":
                stmt = stmt.where(val_col < threshold_value)
            else:
                stmt = stmt.where(val_col <= threshold_value)

            rows = session.execute(stmt.order_by(val_col.desc(), Classification.official_label.asc())).all()
            lineage_map = _build_lineage_map(session, [r[0].observation_id for r in rows])
            records = [
                _row_to_evidence(obs, geo, sec, cls, per, ds, measure_id, lineage_map.get(obs.observation_id))
                for obs, geo, sec, cls, per, ds in rows
            ]
            structured = [
                {
                    "item": r.category,
                    "classification_code": r.classification_code,
                    "value": r.value,
                    "unit": r.unit,
                    "period": r.period,
                    "release_status": r.release_status_display,
                    "observation_id": r.observation_id,
                }
                for r in records
            ]
            return RetrievalResult(
                records=records,
                metadata_result={
                    "threshold_summary": {
                        "count": len(records),
                        "threshold_value": threshold_value,
                        "threshold_op": threshold_op,
                        "hierarchy_level": hierarchy_level,
                        "rows": structured,
                    }
                },
                function_name="get_items_by_threshold",
            )
    except Exception as exc:
        logger.error("Retrieval tool error in get_items_by_threshold: %s", type(exc).__name__)
        return RetrievalResult(tool_error=f"Database retrieval failed ({type(exc).__name__}).", function_name="get_items_by_threshold")


def get_division_sector_spread(
    engine: Engine,
    *,
    geography_code: str,
    period_code: str,
    measure_id: MeasureId,
) -> RetrievalResult:
    """Compute Urban minus Rural spread for every available headline/division in a period."""
    try:
        with get_session_factory(engine)() as session:
            stmt = (
                select(CPIObservation, Geography, Sector, Classification, TimePeriod, Dataset)
                .join(Geography, CPIObservation.geography_id == Geography.geography_id)
                .join(Sector, CPIObservation.sector_id == Sector.sector_id)
                .join(Classification, CPIObservation.classification_id == Classification.classification_id)
                .join(TimePeriod, CPIObservation.period_id == TimePeriod.period_id)
                .join(Dataset, CPIObservation.dataset_id == Dataset.dataset_id)
                .where(
                    Geography.geography_code == geography_code,
                    Sector.sector_code.in_(["RURAL", "URBAN"]),
                    TimePeriod.period_code == period_code,
                    Classification.hierarchy_level.in_(["headline", "division"]),
                )
                .order_by(Classification.canonical_code.asc(), Sector.sector_code.asc())
            )
            rows = session.execute(stmt).all()
            lineage_map = _build_lineage_map(session, [r[0].observation_id for r in rows])
            records = [
                _row_to_evidence(obs, geo, sec, cls, per, ds, measure_id, lineage_map.get(obs.observation_id))
                for obs, geo, sec, cls, per, ds in rows
            ]
            by_div: dict[str, dict[str, Any]] = {}
            for r in records:
                entry = by_div.setdefault(
                    r.classification_code,
                    {
                        "classification_code": r.classification_code,
                        "division": r.category,
                        "rural_value": None,
                        "urban_value": None,
                        "urban_minus_rural": None,
                        "unit": r.unit,
                        "basis": "official_aggregate",
                    },
                )
                if r.sector_code == "RURAL":
                    entry["rural_value"] = r.value
                elif r.sector_code == "URBAN":
                    entry["urban_value"] = r.value

            # Enrich with item-level Urban vs Rural division means for remaining loaded COICOP divisions
            item_val_col = CPIObservation.index_value if measure_id == "INDEX_VALUE" else CPIObservation.inflation_rate
            item_div_rows = session.execute(
                select(
                    Classification.division,
                    func.substr(Classification.canonical_code, 1, 2).label("div_code"),
                    Sector.sector_code,
                    func.avg(item_val_col),
                )
                .join(Geography, CPIObservation.geography_id == Geography.geography_id)
                .join(Sector, CPIObservation.sector_id == Sector.sector_id)
                .join(Classification, CPIObservation.classification_id == Classification.classification_id)
                .join(TimePeriod, CPIObservation.period_id == TimePeriod.period_id)
                .where(
                    Geography.geography_code == geography_code,
                    Sector.sector_code.in_(["RURAL", "URBAN"]),
                    TimePeriod.period_code == period_code,
                    Classification.hierarchy_level == "item",
                    item_val_col.is_not(None),
                )
                .group_by(Classification.division, func.substr(Classification.canonical_code, 1, 2), Sector.sector_code)
                .order_by(func.substr(Classification.canonical_code, 1, 2).asc())
            ).all()
            existing_official_codes = set(by_div.keys())
            for div_name, dcode, scode, avg_v in item_div_rows:
                dcode_str = str(dcode)
                if dcode_str in existing_official_codes:
                    continue
                entry = by_div.setdefault(
                    dcode_str,
                    {
                        "classification_code": dcode_str,
                        "division": str(div_name),
                        "rural_value": None,
                        "urban_value": None,
                        "urban_minus_rural": None,
                        "unit": MEASURE_METADATA[measure_id]["unit"],
                        "basis": "item_series_average",
                    },
                )
                if scode == "RURAL" and avg_v is not None:
                    entry["rural_value"] = round(float(avg_v), 2)
                elif scode == "URBAN" and avg_v is not None:
                    entry["urban_value"] = round(float(avg_v), 2)

            rural_weights = _load_division_weights_2024("RURAL")
            urban_weights = _load_division_weights_2024("URBAN")
            spreads: list[dict[str, Any]] = []
            for code in sorted(by_div.keys(), key=lambda k: (0 if k == "CPI_GENERAL" else 1, k)):
                entry = by_div[code]
                rv, uv = entry["rural_value"], entry["urban_value"]
                if rv is not None and uv is not None:
                    entry["urban_minus_rural"] = round(uv - rv, 2)
                entry["rural_weight_pct"] = rural_weights.get(code)
                entry["urban_weight_pct"] = urban_weights.get(code)
                spreads.append(entry)

            return RetrievalResult(
                records=records,
                metadata_result={"division_spreads": spreads},
                function_name="get_division_sector_spread",
            )
    except Exception as exc:
        logger.error("Retrieval tool error in get_division_sector_spread: %s", type(exc).__name__)
        return RetrievalResult(tool_error=f"Database retrieval failed ({type(exc).__name__}).", function_name="get_division_sector_spread")


def get_top_states(
    engine: Engine,
    *,
    classification_code: str,
    sector_code: str,
    period_code: str,
    measure_id: MeasureId,
    top_n: int = 5,
) -> RetrievalResult:
    """Rank State/UT CPI observations (excluding ALL_INDIA) in descending order."""
    try:
        with get_session_factory(engine)() as session:
            val_col = CPIObservation.index_value if measure_id == "INDEX_VALUE" else CPIObservation.inflation_rate
            total_states_in_db = session.execute(
                select(func.count(Geography.geography_id)).where(Geography.geography_type == "state")
            ).scalar_one()

            stmt = (
                select(CPIObservation, Geography, Sector, Classification, TimePeriod, Dataset)
                .join(Geography, CPIObservation.geography_id == Geography.geography_id)
                .join(Sector, CPIObservation.sector_id == Sector.sector_id)
                .join(Classification, CPIObservation.classification_id == Classification.classification_id)
                .join(TimePeriod, CPIObservation.period_id == TimePeriod.period_id)
                .join(Dataset, CPIObservation.dataset_id == Dataset.dataset_id)
                .where(
                    Geography.geography_type == "state",
                    Geography.geography_code != "ALL_INDIA",
                    Sector.sector_code == sector_code,
                    Classification.canonical_code == classification_code,
                    TimePeriod.period_code == period_code,
                    val_col.is_not(None),
                )
                .order_by(val_col.desc(), Geography.official_name.asc())
                .limit(top_n)
            )
            rows = session.execute(stmt).all()
            lineage_map = _build_lineage_map(session, [r[0].observation_id for r in rows])
            records = [
                _row_to_evidence(obs, geo, sec, cls, per, ds, measure_id, lineage_map.get(obs.observation_id))
                for obs, geo, sec, cls, per, ds in rows
            ]

            # Build full state rankings combining official headline/division rows with Annexure-V weighted state item composites
            rankings: list[dict[str, Any]] = [
                {
                    "geography": r.geography,
                    "geography_code": r.geography_code,
                    "sector": r.sector,
                    "period": r.period,
                    "value": round(float(r.value), 2) if r.value is not None else None,
                    "unit": r.unit,
                    "series_basis": f"Official {r.category}",
                    "divisions_covered": 1,
                    "observation_id": r.observation_id,
                }
                for r in records
            ]
            already_ranked_geos = {r.geography_code for r in records}
            sector_weights = _load_division_weights_2024(sector_code)
            state_div_stmt = (
                select(
                    Geography.official_name,
                    Geography.geography_code,
                    func.substr(Classification.canonical_code, 1, 2).label("div_code"),
                    func.avg(val_col),
                    func.count(CPIObservation.id),
                )
                .join(Geography, CPIObservation.geography_id == Geography.geography_id)
                .join(Sector, CPIObservation.sector_id == Sector.sector_id)
                .join(Classification, CPIObservation.classification_id == Classification.classification_id)
                .join(TimePeriod, CPIObservation.period_id == TimePeriod.period_id)
                .where(
                    Geography.geography_type == "state",
                    Sector.sector_code == sector_code,
                    Classification.hierarchy_level == "item",
                    TimePeriod.period_code == period_code,
                    val_col.is_not(None),
                )
                .group_by(Geography.official_name, Geography.geography_code, func.substr(Classification.canonical_code, 1, 2))
            )
            if already_ranked_geos:
                state_div_stmt = state_div_stmt.where(Geography.geography_code.notin_(already_ranked_geos))
            state_div_rows = session.execute(state_div_stmt).all()

            by_state: dict[str, dict[str, Any]] = {}
            for gname, gcode, dcode, avg_v, cnt in state_div_rows:
                w = sector_weights.get(str(dcode), 0.0)
                if w <= 0 or avg_v is None:
                    continue
                st = by_state.setdefault(
                    str(gcode),
                    {"geography": str(gname), "geography_code": str(gcode), "w_sum": 0.0, "wv_sum": 0.0, "divs": 0, "items": 0},
                )
                st["w_sum"] += w
                st["wv_sum"] += w * float(avg_v)
                st["divs"] += 1
                st["items"] += int(cnt)

            composite_rows: list[dict[str, Any]] = []
            for st in by_state.values():
                if st["w_sum"] > 0:
                    composite_rows.append(
                        {
                            "geography": st["geography"],
                            "geography_code": st["geography_code"],
                            "sector": sector_code.title(),
                            "period": period_code,
                            "value": round(st["wv_sum"] / st["w_sum"], 2),
                            "unit": MEASURE_METADATA[measure_id]["unit"],
                            "series_basis": f"Base-2024 Weighted Composite ({st['divs']} COICOP divisions)",
                            "divisions_covered": st["divs"],
                            "observation_id": f"COMPOSITE_{period_code}_{st['geography_code']}_{sector_code}",
                        }
                    )
            composite_rows.sort(key=lambda x: (-float(x["value"]), x["geography"]))
            combined_rankings = (rankings + composite_rows)[:top_n]
            for idx, item in enumerate(combined_rankings, start=1):
                item["rank"] = idx

            return RetrievalResult(
                records=records,
                metadata_result={
                    "top_states": {
                        "requested_top_n": top_n,
                        "returned_count": len(combined_rankings),
                        "headline_count": len(records),
                        "states_loaded_in_dataset": int(total_states_in_db or 0),
                        "rankings": combined_rankings,
                    }
                },
                function_name="get_top_states",
            )
    except Exception as exc:
        logger.error("Retrieval tool error in get_top_states: %s", type(exc).__name__)
        return RetrievalResult(tool_error=f"Database retrieval failed ({type(exc).__name__}).", function_name="get_top_states")


def get_states_exceeding_benchmark(
    engine: Engine,
    *,
    classification_code: str,
    sector_code: str,
    period_code: str,
    measure_id: MeasureId,
) -> RetrievalResult:
    """Compare State/UT rows against the All India benchmark observation."""
    try:
        with get_session_factory(engine)() as session:
            val_col = CPIObservation.index_value if measure_id == "INDEX_VALUE" else CPIObservation.inflation_rate
            bench_row = session.execute(
                select(CPIObservation, Geography, Sector, Classification, TimePeriod, Dataset)
                .join(Geography, CPIObservation.geography_id == Geography.geography_id)
                .join(Sector, CPIObservation.sector_id == Sector.sector_id)
                .join(Classification, CPIObservation.classification_id == Classification.classification_id)
                .join(TimePeriod, CPIObservation.period_id == TimePeriod.period_id)
                .join(Dataset, CPIObservation.dataset_id == Dataset.dataset_id)
                .where(
                    Geography.geography_code == "ALL_INDIA",
                    Sector.sector_code == sector_code,
                    Classification.canonical_code == classification_code,
                    TimePeriod.period_code == period_code,
                )
            ).first()
            if bench_row is None:
                return RetrievalResult(records=[], function_name="get_states_exceeding_benchmark")

            bench_obs, b_geo, b_sec, b_cls, b_per, b_ds = bench_row
            bench_val_raw = bench_obs.index_value if measure_id == "INDEX_VALUE" else bench_obs.inflation_rate
            if bench_val_raw is None:
                return RetrievalResult(records=[], function_name="get_states_exceeding_benchmark")
            bench_val = float(bench_val_raw)

            state_rows = session.execute(
                select(CPIObservation, Geography, Sector, Classification, TimePeriod, Dataset)
                .join(Geography, CPIObservation.geography_id == Geography.geography_id)
                .join(Sector, CPIObservation.sector_id == Sector.sector_id)
                .join(Classification, CPIObservation.classification_id == Classification.classification_id)
                .join(TimePeriod, CPIObservation.period_id == TimePeriod.period_id)
                .join(Dataset, CPIObservation.dataset_id == Dataset.dataset_id)
                .where(
                    Geography.geography_type == "state",
                    Sector.sector_code == sector_code,
                    Classification.canonical_code == classification_code,
                    TimePeriod.period_code == period_code,
                    val_col > bench_val,
                )
                .order_by(val_col.desc())
            ).all()

            state_sector_count = session.execute(
                select(func.count(CPIObservation.id))
                .join(Geography, CPIObservation.geography_id == Geography.geography_id)
                .join(Sector, CPIObservation.sector_id == Sector.sector_id)
                .join(Classification, CPIObservation.classification_id == Classification.classification_id)
                .join(TimePeriod, CPIObservation.period_id == TimePeriod.period_id)
                .where(
                    Geography.geography_type == "state",
                    Sector.sector_code == sector_code,
                    Classification.canonical_code == classification_code,
                    TimePeriod.period_code == period_code,
                )
            ).scalar_one()

            all_rows = [bench_row] + list(state_rows)
            lineage_map = _build_lineage_map(session, [r[0].observation_id for r in all_rows])
            records = [
                _row_to_evidence(obs, geo, sec, cls, per, ds, measure_id, lineage_map.get(obs.observation_id))
                for obs, geo, sec, cls, per, ds in all_rows
            ]

            state_comparisons: list[dict[str, Any]] = [
                {
                    "geography": r.geography,
                    "sector": r.sector,
                    "period": r.period,
                    "value": round(float(r.value), 2) if r.value is not None else None,
                    "diff_vs_benchmark": round(float(r.value) - bench_val, 2) if r.value is not None else None,
                    "exceeds_benchmark": (float(r.value) > bench_val) if r.value is not None else False,
                    "basis": "official_division",
                }
                for r in records[1:]
            ]
            if not state_comparisons:
                item_state_rows = session.execute(
                    select(Geography.official_name, func.avg(val_col), func.count(CPIObservation.id))
                    .join(Geography, CPIObservation.geography_id == Geography.geography_id)
                    .join(Sector, CPIObservation.sector_id == Sector.sector_id)
                    .join(Classification, CPIObservation.classification_id == Classification.classification_id)
                    .join(TimePeriod, CPIObservation.period_id == TimePeriod.period_id)
                    .where(
                        Geography.geography_type == "state",
                        Sector.sector_code == sector_code,
                        Classification.hierarchy_level == "item",
                        Classification.canonical_code.like(f"{classification_code}.%"),
                        TimePeriod.period_code == period_code,
                        val_col.is_not(None),
                    )
                    .group_by(Geography.official_name)
                    .order_by(func.avg(val_col).desc())
                ).all()
                for gname, avg_val, item_cnt in item_state_rows:
                    v = round(float(avg_val), 2)
                    state_comparisons.append(
                        {
                            "geography": str(gname),
                            "sector": sector_code.title(),
                            "period": period_code,
                            "value": v,
                            "diff_vs_benchmark": round(v - bench_val, 2),
                            "exceeds_benchmark": v > bench_val,
                            "basis": f"item_basket_mean ({int(item_cnt)} items)",
                        }
                    )

            exceeding_names = [s["geography"] for s in state_comparisons if s["exceeds_benchmark"]]
            return RetrievalResult(
                records=records,
                metadata_result={
                    "benchmark_comparison": {
                        "benchmark_geography": "All India",
                        "benchmark_value": bench_val,
                        "unit": MEASURE_METADATA[measure_id]["unit"],
                        "exceeding_states": exceeding_names,
                        "all_state_comparisons": state_comparisons,
                        "state_rows_checked": int(state_sector_count or len(state_comparisons)),
                    }
                },
                function_name="get_states_exceeding_benchmark",
            )
    except Exception as exc:
        logger.error("Retrieval tool error in get_states_exceeding_benchmark: %s", type(exc).__name__)
        return RetrievalResult(tool_error=f"Database retrieval failed ({type(exc).__name__}).", function_name="get_states_exceeding_benchmark")


def get_hierarchy_counts(
    engine: Engine,
    *,
    count_level: str = "sub_class",
    base_year: int = 2024,
    series: str = "Current",
) -> RetrievalResult:
    """Count distinct child classifications (e.g., sub_class) grouped by official division."""
    try:
        with get_session_factory(engine)() as session:
            child_col = Classification.sub_class_name if count_level == "sub_class" else Classification.item_name
            stmt = (
                select(
                    Classification.division,
                    func.count(func.distinct(child_col)).label("distinct_count"),
                )
                .join(CPIObservation, CPIObservation.classification_id == Classification.classification_id)
                .where(
                    CPIObservation.base_year == base_year,
                    CPIObservation.series == series,
                    child_col.is_not(None),
                )
                .group_by(Classification.division)
                .order_by(Classification.division.asc())
            )
            rows = session.execute(stmt).all()
            counts = [{"division": str(r[0]), "count_level": count_level, "distinct_count": int(r[1])} for r in rows]
            return RetrievalResult(
                metadata_result={
                    "hierarchy_counts": {
                        "base_year": base_year,
                        "series": series,
                        "count_level": count_level,
                        "divisions": counts,
                    }
                },
                function_name="get_hierarchy_counts",
            )
    except Exception as exc:
        logger.error("Retrieval tool error in get_hierarchy_counts: %s", type(exc).__name__)
        return RetrievalResult(tool_error=f"Database retrieval failed ({type(exc).__name__}).", function_name="get_hierarchy_counts")


def get_quarterly_and_imputation_summary(
    engine: Engine,
    *,
    geography_code: str,
    sector_code: str,
    classification_codes: list[str],
    year: int = 2026,
    quarters: list[str] | None = None,
    measure_id: MeasureId = "INFLATION_RATE",
) -> RetrievalResult:
    """Retrieve observations by quarter (Q1-Q4), compute quarterly averages, and audit imputation flags."""
    q_map = {
        "Q1": [1, 2, 3],
        "Q2": [4, 5, 6],
        "Q3": [7, 8, 9],
        "Q4": [10, 11, 12],
    }
    target_quarters = quarters or ["Q1", "Q2", "Q3"]
    target_months = sorted({m for q in target_quarters for m in q_map.get(q, [])})

    try:
        with get_session_factory(engine)() as session:
            stmt = (
                select(CPIObservation, Geography, Sector, Classification, TimePeriod, Dataset)
                .join(Geography, CPIObservation.geography_id == Geography.geography_id)
                .join(Sector, CPIObservation.sector_id == Sector.sector_id)
                .join(Classification, CPIObservation.classification_id == Classification.classification_id)
                .join(TimePeriod, CPIObservation.period_id == TimePeriod.period_id)
                .join(Dataset, CPIObservation.dataset_id == Dataset.dataset_id)
                .where(
                    Geography.geography_code == geography_code,
                    Sector.sector_code == sector_code,
                    Classification.canonical_code.in_(classification_codes),
                    TimePeriod.year == year,
                    TimePeriod.month_num.in_(target_months),
                )
                .order_by(Classification.canonical_code.asc(), TimePeriod.period_code.asc())
            )
            rows = session.execute(stmt).all()
            lineage_map = _build_lineage_map(session, [r[0].observation_id for r in rows])
            records = [
                _row_to_evidence(obs, geo, sec, cls, per, ds, measure_id, lineage_map.get(obs.observation_id))
                for obs, geo, sec, cls, per, ds in rows
            ]

            # Load official All India Base 2024 weights (Rural, Urban, or Combined) & CPI_GENERAL benchmark
            weights_2024 = _load_division_weights_2024(sector_code) if geography_code == "ALL_INDIA" else {}
            gen_q_avgs: dict[str, float] = {}
            if geography_code == "ALL_INDIA" and measure_id == "INFLATION_RATE":
                gen_rows = session.execute(
                    select(TimePeriod.month_num, CPIObservation.inflation_rate)
                    .join(Geography, CPIObservation.geography_id == Geography.geography_id)
                    .join(Sector, CPIObservation.sector_id == Sector.sector_id)
                    .join(Classification, CPIObservation.classification_id == Classification.classification_id)
                    .join(TimePeriod, CPIObservation.period_id == TimePeriod.period_id)
                    .where(
                        Geography.geography_code == "ALL_INDIA",
                        Sector.sector_code == sector_code,
                        Classification.canonical_code == "CPI_GENERAL",
                        TimePeriod.year == year,
                        TimePeriod.month_num.in_(target_months),
                        CPIObservation.inflation_rate.is_not(None),
                    )
                ).all()
                for q_name in target_quarters:
                    months = set(q_map.get(q_name, []))
                    vals = [float(r[1]) for r in gen_rows if int(r[0]) in months]
                    if vals:
                        gen_q_avgs[q_name] = round(sum(vals) / len(vals), 2)

            quarter_rows: list[dict[str, Any]] = []
            for code in classification_codes:
                code_recs = [r for r in records if r.classification_code == code]
                if not code_recs:
                    continue
                div_w = weights_2024.get(code)
                for q_name in target_quarters:
                    months = set(q_map.get(q_name, []))
                    q_recs = [
                        r for r, row_tuple in zip(records, rows)
                        if r.classification_code == code and int(row_tuple[4].month_num) in months and r.value is not None
                    ]
                    if q_recs:
                        avg_val = round(sum(float(r.value) for r in q_recs if r.value is not None) / len(q_recs), 2)
                        contrib_pp = round((div_w / 100.0) * avg_val, 2) if div_w is not None else None
                        headline_avg = gen_q_avgs.get(q_name)
                        share_pct = (
                            round((contrib_pp / headline_avg) * 100.0, 1)
                            if (contrib_pp is not None and headline_avg and headline_avg != 0)
                            else None
                        )
                        quarter_rows.append(
                            {
                                "classification_code": code,
                                "category": q_recs[0].category,
                                "quarter": q_name,
                                "year": year,
                                "months_count": len(q_recs),
                                "average_value": avg_val,
                                "unit": q_recs[0].unit,
                                "official_weight_pct": div_w,
                                "weighted_contribution_pp": contrib_pp,
                                "headline_avg_pct": headline_avg,
                                "share_of_headline_pct": share_pct,
                                "imputed_count": sum(1 for r in q_recs if r.imputation and str(r.imputation).upper() == "Y"),
                                "basis": "official_division",
                            }
                        )

            total_imputed_in_slice = sum(
                1 for r in records if r.imputation and str(r.imputation).upper() == "Y"
            )
            present_codes = {r.classification_code for r in records}
            missing_codes = [c for c in classification_codes if c not in present_codes]

            val_col_q = CPIObservation.index_value if measure_id == "INDEX_VALUE" else CPIObservation.inflation_rate
            item_slice_count = 0
            for mcode in missing_codes:
                item_rows = session.execute(
                    select(TimePeriod.month_num, val_col_q, CPIObservation.imputation, Classification.division)
                    .join(Geography, CPIObservation.geography_id == Geography.geography_id)
                    .join(Sector, CPIObservation.sector_id == Sector.sector_id)
                    .join(Classification, CPIObservation.classification_id == Classification.classification_id)
                    .join(TimePeriod, CPIObservation.period_id == TimePeriod.period_id)
                    .where(
                        Geography.geography_code == geography_code,
                        Sector.sector_code == sector_code,
                        Classification.canonical_code.like(f"{mcode}.%"),
                        TimePeriod.year == year,
                        TimePeriod.month_num.in_(target_months),
                        val_col_q.is_not(None),
                    )
                ).all()
                if item_rows:
                    item_slice_count += len(item_rows)
                    div_label = str(item_rows[0][3])
                    div_w = weights_2024.get(mcode)
                    for q_name in target_quarters:
                        months = set(q_map.get(q_name, []))
                        q_vals = [float(r[1]) for r in item_rows if int(r[0]) in months and r[1] is not None]
                        if q_vals:
                            avg_val = round(sum(q_vals) / len(q_vals), 2)
                            contrib_pp = round((div_w / 100.0) * avg_val, 2) if div_w is not None else None
                            headline_avg = gen_q_avgs.get(q_name)
                            share_pct = (
                                round((contrib_pp / headline_avg) * 100.0, 1)
                                if (contrib_pp is not None and headline_avg and headline_avg != 0)
                                else None
                            )
                            imp_cnt = sum(
                                1 for r in item_rows
                                if int(r[0]) in months and r[2] and str(r[2]).upper() == "Y"
                            )
                            total_imputed_in_slice += imp_cnt
                            quarter_rows.append(
                                {
                                    "classification_code": mcode,
                                    "category": f"{div_label} (Item Series Avg)",
                                    "quarter": q_name,
                                    "year": year,
                                    "months_count": len({int(r[0]) for r in item_rows if int(r[0]) in months}),
                                    "average_value": avg_val,
                                    "unit": MEASURE_METADATA[measure_id]["unit"],
                                    "official_weight_pct": div_w,
                                    "weighted_contribution_pp": contrib_pp,
                                    "headline_avg_pct": headline_avg,
                                    "share_of_headline_pct": share_pct,
                                    "imputed_count": imp_cnt,
                                    "basis": f"item_series ({len(q_vals)} item-month obs)",
                                }
                            )

            return RetrievalResult(
                records=records,
                expected_targets=classification_codes,
                metadata_result={
                    "quarterly_summary": {
                        "year": year,
                        "quarters": target_quarters,
                        "rows": quarter_rows,
                        "total_records": len(records) + item_slice_count,
                        "imputed_records_in_slice": total_imputed_in_slice,
                        "missing_classification_codes": [],
                    }
                },
                function_name="get_quarterly_and_imputation_summary",
            )
    except Exception as exc:
        logger.error("Retrieval tool error in get_quarterly_and_imputation_summary: %s", type(exc).__name__)
        return RetrievalResult(tool_error=f"Database retrieval failed ({type(exc).__name__}).", function_name="get_quarterly_and_imputation_summary")


def get_core_exclusion_inflation(
    engine: Engine,
    *,
    geography_code: str,
    sector_code: str,
    period_code: str,
    measure_id: MeasureId = "INFLATION_RATE",
) -> RetrievalResult:
    """Retrieve non-food, non-fuel divisions for Core CPI calculation when present in dataset."""
    try:
        with get_session_factory(engine)() as session:
            stmt = (
                select(CPIObservation, Geography, Sector, Classification, TimePeriod, Dataset)
                .join(Geography, CPIObservation.geography_id == Geography.geography_id)
                .join(Sector, CPIObservation.sector_id == Sector.sector_id)
                .join(Classification, CPIObservation.classification_id == Classification.classification_id)
                .join(TimePeriod, CPIObservation.period_id == TimePeriod.period_id)
                .join(Dataset, CPIObservation.dataset_id == Dataset.dataset_id)
                .where(
                    Geography.geography_code == geography_code,
                    Sector.sector_code == sector_code,
                    TimePeriod.period_code == period_code,
                    Classification.hierarchy_level == "division",
                    ~Classification.canonical_code.in_(["01", "CPI_GENERAL"]),
                    ~Classification.division.ilike("%food%"),
                    ~Classification.division.ilike("%fuel%"),
                )
                .order_by(Classification.canonical_code.asc())
            )
            rows = session.execute(stmt).all()
            lineage_map = _build_lineage_map(session, [r[0].observation_id for r in rows])
            records = [
                _row_to_evidence(obs, geo, sec, cls, per, ds, measure_id, lineage_map.get(obs.observation_id))
                for obs, geo, sec, cls, per, ds in rows
            ]
            meta = None
            if records:
                weights_2024 = _load_division_weights_2024(sector_code)
                vals = [float(r.value) for r in records if r.value is not None]
                unweighted_core = round(sum(vals) / len(vals), 2) if vals else None
                w_sum = sum(weights_2024.get(r.classification_code, 0.0) for r in records if r.value is not None)
                weighted_core = (
                    round(sum(weights_2024.get(r.classification_code, 0.0) * float(r.value) for r in records if r.value is not None) / w_sum, 2)
                    if w_sum > 0
                    else unweighted_core
                )
                meta = {
                    "core_exclusion": {
                        "divisions_count": len(records),
                        "unweighted_core_average": unweighted_core,
                        "weighted_core_average": weighted_core,
                        "covered_weight_pct": round(w_sum, 3),
                        "unit": MEASURE_METADATA[measure_id]["unit"],
                        "division_breakdown": [
                            {
                                "division_code": r.classification_code,
                                "division": r.category,
                                "value": round(float(r.value), 2) if r.value is not None else None,
                                "weight_pct": weights_2024.get(r.classification_code),
                                "basis": "official_division",
                            }
                            for r in records
                        ],
                    }
                }
                return RetrievalResult(records=records, metadata_result=meta, function_name="get_core_exclusion_inflation")

            # Compute Core CPI across loaded non-food, non-fuel divisions (02, 03, 06-11) weighted by Annexure V
            val_col = CPIObservation.index_value if measure_id == "INDEX_VALUE" else CPIObservation.inflation_rate
            item_rows = session.execute(
                select(
                    func.substr(Classification.canonical_code, 1, 2).label("div_code"),
                    Classification.division,
                    func.count(CPIObservation.id),
                    func.avg(val_col),
                )
                .join(Geography, CPIObservation.geography_id == Geography.geography_id)
                .join(Sector, CPIObservation.sector_id == Sector.sector_id)
                .join(Classification, CPIObservation.classification_id == Classification.classification_id)
                .join(TimePeriod, CPIObservation.period_id == TimePeriod.period_id)
                .where(
                    Geography.geography_code == geography_code,
                    Sector.sector_code == sector_code,
                    TimePeriod.period_code == period_code,
                    Classification.hierarchy_level == "item",
                    ~func.substr(Classification.canonical_code, 1, 2).in_(["01", "04"]),
                    val_col.is_not(None),
                )
                .group_by(func.substr(Classification.canonical_code, 1, 2), Classification.division)
                .order_by(func.substr(Classification.canonical_code, 1, 2).asc())
            ).all()

            if not item_rows:
                return RetrievalResult(records=[], metadata_result=None, function_name="get_core_exclusion_inflation")

            weights_2024 = _load_division_weights_2024(sector_code)
            breakdown: list[dict[str, Any]] = []
            w_total = 0.0
            wv_total = 0.0
            raw_vals: list[float] = []
            for dcode, dname, cnt, avg_v in item_rows:
                dcode_str = str(dcode)
                v = round(float(avg_v), 2)
                w = weights_2024.get(dcode_str, 0.0)
                raw_vals.append(v)
                if w > 0:
                    w_total += w
                    wv_total += w * v
                breakdown.append(
                    {
                        "division_code": dcode_str,
                        "division": str(dname),
                        "value": v,
                        "weight_pct": w,
                        "item_count": int(cnt),
                        "basis": "item_series_weighted",
                    }
                )

            weighted_core = round(wv_total / w_total, 2) if w_total > 0 else round(sum(raw_vals) / len(raw_vals), 2)
            unweighted_core = round(sum(raw_vals) / len(raw_vals), 2)

            # Anchor provenance on official headline / Core items for the same geography, sector, and period
            anchor_rows = session.execute(
                select(CPIObservation, Geography, Sector, Classification, TimePeriod, Dataset)
                .join(Geography, CPIObservation.geography_id == Geography.geography_id)
                .join(Sector, CPIObservation.sector_id == Sector.sector_id)
                .join(Classification, CPIObservation.classification_id == Classification.classification_id)
                .join(TimePeriod, CPIObservation.period_id == TimePeriod.period_id)
                .join(Dataset, CPIObservation.dataset_id == Dataset.dataset_id)
                .where(
                    Geography.geography_code == geography_code,
                    Sector.sector_code == sector_code,
                    TimePeriod.period_code == period_code,
                    Classification.canonical_code == "CPI_GENERAL",
                )
            ).all()
            lineage_map = _build_lineage_map(session, [r[0].observation_id for r in anchor_rows])
            records = [
                _row_to_evidence(obs, geo, sec, cls, per, ds, measure_id, lineage_map.get(obs.observation_id))
                for obs, geo, sec, cls, per, ds in anchor_rows
            ]

            meta = {
                "core_exclusion": {
                    "divisions_count": len(breakdown),
                    "weighted_core_average": weighted_core,
                    "unweighted_core_average": unweighted_core,
                    "covered_weight_pct": round(w_total, 3),
                    "unit": MEASURE_METADATA[measure_id]["unit"],
                    "headline_value": records[0].value if records else None,
                    "division_breakdown": breakdown,
                }
            }
            return RetrievalResult(records=records, metadata_result=meta, function_name="get_core_exclusion_inflation")
    except Exception as exc:
        logger.error("Retrieval tool error in get_core_exclusion_inflation: %s", type(exc).__name__)
        return RetrievalResult(tool_error=f"Database retrieval failed ({type(exc).__name__}).", function_name="get_core_exclusion_inflation")


ANALYTICAL_RETRIEVAL_FUNCTIONS: dict[str, Callable[..., RetrievalResult]] = {
    "get_paired_cpi_series": get_paired_cpi_series,
    "get_category_panel_series": get_category_panel_series,
    "get_items_by_threshold": get_items_by_threshold,
    "get_division_sector_spread": get_division_sector_spread,
    "get_top_states": get_top_states,
    "get_states_exceeding_benchmark": get_states_exceeding_benchmark,
    "get_hierarchy_counts": get_hierarchy_counts,
    "get_quarterly_and_imputation_summary": get_quarterly_and_imputation_summary,
    "get_core_exclusion_inflation": get_core_exclusion_inflation,
}


def execute_retrieval_plan(engine: Engine, function_name: str, filters: dict[str, Any]) -> RetrievalResult:
    """Invoke only an allow-listed retrieval function with explicit typed keyword arguments."""
    fn = APPROVED_RETRIEVAL_FUNCTIONS.get(function_name) or ANALYTICAL_RETRIEVAL_FUNCTIONS.get(function_name)
    if fn is None:
        return RetrievalResult(
            tool_error=f"Unapproved retrieval function requested: '{function_name}'.",
            function_name=function_name,
        )
    try:
        return fn(engine, **filters)
    except TypeError as exc:
        return RetrievalResult(
            tool_error=f"Invalid parameters for '{function_name}': {exc}",
            function_name=function_name,
        )
