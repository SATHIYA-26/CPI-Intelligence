"""Layer C approved, parameterized SQL retrieval functions over PostgreSQL."""

from __future__ import annotations

import logging
from typing import Any, Callable, Optional

from sqlalchemy import select
from sqlalchemy.engine import Engine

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
                stmt = stmt.where(Classification.canonical_code.in_(classification_codes))
            if period_codes:
                stmt = stmt.where(TimePeriod.period_code.in_(period_codes))
            if start_period:
                stmt = stmt.where(TimePeriod.period_code >= start_period)
            if end_period:
                stmt = stmt.where(TimePeriod.period_code <= end_period)
            if hierarchy_level:
                stmt = stmt.where(Classification.hierarchy_level == hierarchy_level)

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


def execute_retrieval_plan(engine: Engine, function_name: str, filters: dict[str, Any]) -> RetrievalResult:
    """Invoke only an allow-listed retrieval function with explicit typed keyword arguments."""
    fn = APPROVED_RETRIEVAL_FUNCTIONS.get(function_name)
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
