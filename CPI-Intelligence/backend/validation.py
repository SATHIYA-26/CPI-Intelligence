"""Layer C deterministic evidence validator: checks filters, nulls, duplicates, conflicts, and provenance."""

from __future__ import annotations

from typing import Optional

from backend.evidence import (
    ComparisonDelta,
    EvidenceBundle,
    EvidenceRecord,
    MeasureId,
    QueryPlan,
    SystemStatus,
)
from backend.retrieval import MEASURE_METADATA, RetrievalResult


def _validate_filter_match(plan: QueryPlan, record: EvidenceRecord) -> Optional[str]:
    """Verify a retrieved record strictly matches the requested plan filters."""
    f = plan.filters
    if "geography_code" in f and f["geography_code"] and record.geography_code != f["geography_code"]:
        return f"Geography mismatch: expected {f['geography_code']}, got {record.geography_code}"
    if "geography_codes" in f and f["geography_codes"] and record.geography_code not in f["geography_codes"]:
        return f"Geography mismatch: {record.geography_code} not in {f['geography_codes']}"
    if "sector_code" in f and f["sector_code"] and record.sector_code != f["sector_code"]:
        return f"Sector mismatch: expected {f['sector_code']}, got {record.sector_code}"
    if "sector_codes" in f and f["sector_codes"] and record.sector_code not in f["sector_codes"]:
        return f"Sector mismatch: {record.sector_code} not in {f['sector_codes']}"
    if "classification_code" in f and f["classification_code"] and record.classification_code != f["classification_code"]:
        return f"Category mismatch: expected {f['classification_code']}, got {record.classification_code}"
    if "classification_codes" in f and f["classification_codes"]:
        if f.get("allow_prefix_fallback"):
            ok_cat = any(
                record.classification_code == c or record.classification_code.startswith(f"{c}.")
                for c in f["classification_codes"]
            )
            if not ok_cat:
                return f"Category mismatch: {record.classification_code} not in {f['classification_codes']} (or child prefix)"
        elif record.classification_code not in f["classification_codes"]:
            return f"Category mismatch: {record.classification_code} not in {f['classification_codes']}"
    if "period_code" in f and f["period_code"] and record.period != f["period_code"]:
        return f"Period mismatch: expected {f['period_code']}, got {record.period}"
    if "period_codes" in f and f["period_codes"] and record.period not in f["period_codes"]:
        return f"Period mismatch: {record.period} not in {f['period_codes']}"
    return None


def _compute_comparisons(plan: QueryPlan, records: list[EvidenceRecord]) -> list[ComparisonDelta]:
    """Compute unit-safe deltas for comparison operations."""
    if len(records) < 2:
        return []
    if plan.operation not in (
        "PERIOD_COMPARISON",
        "GEOGRAPHY_COMPARISON",
        "SECTOR_COMPARISON",
        "CATEGORY_COMPARISON",
    ):
        return []

    def _label(rec: EvidenceRecord) -> str:
        if plan.operation == "PERIOD_COMPARISON":
            return rec.period
        if plan.operation == "GEOGRAPHY_COMPARISON":
            return rec.geography
        if plan.operation == "SECTOR_COMPARISON":
            return rec.sector
        return f"{rec.category} ({rec.classification_code})"

    deltas: list[ComparisonDelta] = []
    base = records[0]
    for other in records[1:]:
        if base.value is None or other.value is None:
            continue
        diff = round(other.value - base.value, 2)
        if base.measure_id == "INFLATION_RATE":
            deltas.append(
                ComparisonDelta(
                    from_label=_label(base),
                    to_label=_label(other),
                    from_value=base.value,
                    to_value=other.value,
                    difference=diff,
                    difference_unit="percentage_points",
                    percent_change=None,
                )
            )
        else:
            pct = round(((other.value - base.value) / base.value) * 100, 2) if base.value != 0 else None
            deltas.append(
                ComparisonDelta(
                    from_label=_label(base),
                    to_label=_label(other),
                    from_value=base.value,
                    to_value=other.value,
                    difference=diff,
                    difference_unit="index_points",
                    percent_change=pct,
                )
            )
    return deltas


def _find_missing_targets(plan: QueryPlan, records: list[EvidenceRecord], expected_targets: list[str]) -> list[str]:
    if not expected_targets:
        return []
    if plan.function_name == "compare_cpi_periods":
        present = {r.period for r in records}
    elif plan.function_name == "get_cpi_by_geography":
        present = {r.geography_code for r in records}
    elif plan.function_name == "get_cpi_by_sector":
        present = {r.sector_code for r in records}
    elif plan.function_name in ("get_cpi_by_category", "get_quarterly_and_imputation_summary"):
        present = {r.classification_code for r in records}
    else:
        return []
    return [t for t in expected_targets if t not in present]


def validate_evidence(
    plan: QueryPlan,
    result: RetrievalResult,
    requested_measure: Optional[MeasureId] = None,
) -> EvidenceBundle:
    """Validate retrieved database results before allowing Answer Generation."""
    events: list[str] = []

    # 1. Database / tool failure check (never treat as NO_DATA)
    if result.tool_error:
        return EvidenceBundle(
            status=SystemStatus.TOOL_ERROR,
            error_message=result.tool_error,
            validation_events=["TOOL_ERROR_DETECTED"],
            retrieval_function=result.function_name or plan.function_name,
        )

    # 2. Metadata-only queries
    if plan.function_name in ("get_available_periods", "get_available_categories", "get_hierarchy_counts"):
        if not result.metadata_result:
            return EvidenceBundle(
                status=SystemStatus.NO_DATA,
                validation_events=["NO_METADATA_FOUND"],
                retrieval_function=plan.function_name,
            )
        structured_rows: list[dict] = []
        summary_title: Optional[str] = None
        meta_status = SystemStatus.VALID
        if "hierarchy_counts" in result.metadata_result:
            hc = result.metadata_result["hierarchy_counts"]
            structured_rows = list(hc.get("divisions", []))
            summary_title = (
                f"Distinct {hc.get('count_level', 'sub_class')} counts per Division "
                f"(Base Year {hc.get('base_year', 2024)}, {hc.get('series', 'Current')})"
            )
        return EvidenceBundle(
            status=meta_status,
            metadata_result=result.metadata_result,
            structured_rows=structured_rows,
            structured_summary_title=summary_title,
            validation_events=["METADATA_VALIDATED"],
            retrieval_function=plan.function_name,
        )

    # 3. Measure consistency check (Case K)
    if requested_measure and plan.measure_id and plan.measure_id != requested_measure:
        return EvidenceBundle(
            status=SystemStatus.INVALID_RESULT,
            error_message=(
                f"Measure mismatch detected: user requested {requested_measure}, "
                f"but query plan targeted {plan.measure_id}."
            ),
            validation_events=["MEASURE_MISMATCH_REJECTED"],
            retrieval_function=result.function_name,
        )

    # 4. Zero matching observations (Case B)
    if not result.records:
        return EvidenceBundle(
            status=SystemStatus.NO_DATA,
            validation_events=["ZERO_MATCHING_OBSERVATIONS"],
            retrieval_function=result.function_name,
        )

    # 5. Filter fidelity, provenance, unit, and null numerical checks
    deduped: dict[tuple[str, str, str, str, str], EvidenceRecord] = {}
    for rec in result.records:
        filter_err = _validate_filter_match(plan, rec)
        if filter_err:
            return EvidenceBundle(
                status=SystemStatus.INVALID_RESULT,
                error_message=filter_err,
                validation_events=["FILTER_MISMATCH_REJECTED"],
                retrieval_function=result.function_name,
            )

        if plan.measure_id and rec.measure_id != plan.measure_id:
            return EvidenceBundle(
                status=SystemStatus.INVALID_RESULT,
                error_message=f"Record measure mismatch: expected {plan.measure_id}, got {rec.measure_id}.",
                validation_events=["RECORD_MEASURE_MISMATCH"],
                retrieval_function=result.function_name,
            )

        expected_unit = MEASURE_METADATA[rec.measure_id]["unit"]
        if rec.unit != expected_unit:
            return EvidenceBundle(
                status=SystemStatus.INVALID_RESULT,
                error_message=f"Unit mismatch on {rec.observation_id}: expected '{expected_unit}', got '{rec.unit}'.",
                validation_events=["UNIT_MISMATCH"],
                retrieval_function=result.function_name,
            )

        if not rec.source_file or not rec.observation_id:
            return EvidenceBundle(
                status=SystemStatus.INVALID_RESULT,
                error_message="Missing source provenance metadata on retrieved observation.",
                validation_events=["PROVENANCE_MISSING"],
                retrieval_function=result.function_name,
            )

        if rec.value is None:
            return EvidenceBundle(
                status=SystemStatus.INVALID_RESULT,
                records=[rec],
                error_message=(
                    "The observation exists, but the requested numerical value is missing in the available dataset."
                ),
                validation_events=["MISSING_NUMERICAL_VALUE"],
                retrieval_function=result.function_name,
            )

        # Case H & I: Identical vs conflicting duplicate detection on same business key
        biz_key = (
            rec.geography_code,
            rec.sector_code,
            rec.classification_code,
            rec.period,
            rec.measure_id,
        )
        if biz_key in deduped:
            existing = deduped[biz_key]
            if existing.value != rec.value:
                return EvidenceBundle(
                    status=SystemStatus.INVALID_RESULT,
                    records=[existing, rec],
                    error_message=(
                        f"Conflicting duplicate records found for {biz_key}: "
                        f"{existing.value} vs {rec.value}."
                    ),
                    validation_events=["CONFLICTING_DUPLICATE_RECORDS"],
                    retrieval_function=result.function_name,
                )
            if "DEDUPLICATED_IDENTICAL_RECORDS" not in events:
                events.append("DEDUPLICATED_IDENTICAL_RECORDS")
            continue

        deduped[biz_key] = rec

    valid_records = list(deduped.values())

    # 6. Case C: Multiple sectors returned on a single-point lookup without sector filter
    if plan.operation == "SINGLE_LOOKUP" and len(valid_records) > 1:
        distinct_sectors = sorted({r.sector for r in valid_records})
        if len(distinct_sectors) > 1:
            return EvidenceBundle(
                status=SystemStatus.NEEDS_CLARIFICATION,
                records=valid_records,
                clarification_question=(
                    f"Multiple sectors exist for this observation ({', '.join(distinct_sectors)}). "
                    "Which sector would you like?"
                ),
                clarification_options=distinct_sectors,
                validation_events=["MULTIPLE_SECTORS_CLARIFICATION"],
                retrieval_function=result.function_name,
            )

    # 7. Case O: Partial comparison check
    missing_targets = _find_missing_targets(plan, valid_records, result.expected_targets)
    partial_comparison = len(missing_targets) > 0
    warnings: list[str] = []
    if partial_comparison:
        events.append("PARTIAL_COMPARISON_MISSING_TARGETS")
        warnings.append(
            f"Some requested comparison targets have no available observations: {', '.join(missing_targets)}."
        )

    events.append("EVIDENCE_VALIDATED")
    comparisons = _compute_comparisons(plan, valid_records)

    structured_rows: list[dict] = []
    summary_title: Optional[str] = None
    final_status = SystemStatus.VALID
    if result.metadata_result:
        if "division_spreads" in result.metadata_result:
            structured_rows = list(result.metadata_result["division_spreads"])
            summary_title = "Urban vs. Rural Inflation Spread by Division"
        elif "threshold_summary" in result.metadata_result:
            ts = result.metadata_result["threshold_summary"]
            structured_rows = list(ts.get("rows", []))
            summary_title = f"Matching {ts.get('hierarchy_level', 'item')}s ({len(structured_rows)} found)"
        elif "top_states" in result.metadata_result:
            ts_meta = result.metadata_result["top_states"]
            structured_rows = list(ts_meta.get("rankings", []))
            summary_title = "State-Level CPI Ranking (Base 2024)"
        elif "quarterly_summary" in result.metadata_result:
            qs = result.metadata_result["quarterly_summary"]
            structured_rows = list(qs.get("rows", []))
            summary_title = f"Quarterly Average, Weighted Contribution & Imputation Audit ({qs.get('year', 2026)})"
        elif "benchmark_comparison" in result.metadata_result:
            bc = result.metadata_result["benchmark_comparison"]
            structured_rows = list(bc.get("all_state_comparisons", [])) or [
                {"geography": r.geography, "sector": r.sector, "period": r.period, "value": r.value, "unit": r.unit}
                for r in valid_records
            ]
            summary_title = f"States Compared Against {bc.get('benchmark_geography', 'All India')} ({bc.get('benchmark_value')})"
        elif "core_exclusion" in result.metadata_result:
            ce = result.metadata_result["core_exclusion"]
            structured_rows = list(ce.get("division_breakdown", []))
            summary_title = "Core CPI Component Breakdown (Excluding Food '01' & Housing/Fuel '04')"

    return EvidenceBundle(
        status=final_status,
        records=valid_records,
        comparisons=comparisons,
        missing_targets=missing_targets,
        partial_comparison=partial_comparison,
        validation_events=events,
        warnings=warnings,
        retrieval_function=result.function_name,
        metadata_result=result.metadata_result,
        structured_rows=structured_rows,
        structured_summary_title=summary_title,
    )
