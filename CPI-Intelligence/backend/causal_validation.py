"""Validation and feasibility assessment for statistical and causal CPI analysis."""

from __future__ import annotations

import math
from typing import Any, Optional

from backend.evidence import (
    AnalyticalResult,
    EvidenceBundle,
    EvidenceRecord,
    FeasibilityCheckResult,
    MeasureId,
    QueryPlan,
    SystemStatus,
)
from backend.retrieval import MEASURE_METADATA, RetrievalResult
from backend.validation import _validate_filter_match

MIN_OBSERVATIONS_REGRESSION = 6
MIN_OBSERVATIONS_TIME_SERIES = 8
MIN_OBSERVATIONS_FORECAST = 24
MIN_OBSERVATIONS_DIFF_IN_DIFF = 12
MIN_OBSERVATIONS_ITS = 16


def _missing_months_in_range(period_codes: list[str]) -> list[str]:
    """Identify missing YYYY-MM calendar months between min and max observed periods."""
    if len(period_codes) < 2:
        return []
    ordered = sorted(set(period_codes))
    try:
        y0, m0 = map(int, ordered[0].split("-"))
        y1, m1 = map(int, ordered[-1].split("-"))
    except ValueError:
        return []

    present = set(ordered)
    missing: list[str] = []
    yr, mo = y0, m0
    while (yr, mo) <= (y1, m1):
        code = f"{yr:04d}-{mo:02d}"
        if code not in present:
            missing.append(code)
        mo += 1
        if mo > 12:
            mo = 1
            yr += 1
    return missing


def validate_analytical_evidence(
    plan: QueryPlan,
    result: RetrievalResult,
    requested_measure: Optional[MeasureId] = None,
) -> tuple[EvidenceBundle, int, int]:
    """Validate raw retrieval output for analytical workflows without silently substituting nulls.

    Returns:
        (EvidenceBundle, missing_value_count, identical_duplicate_count)
    """
    events: list[str] = []

    if result.tool_error:
        return (
            EvidenceBundle(
                status=SystemStatus.TOOL_ERROR,
                error_message=result.tool_error,
                validation_events=["TOOL_ERROR_DETECTED"],
                retrieval_function=result.function_name or plan.function_name,
            ),
            0,
            0,
        )

    if requested_measure and plan.measure_id and plan.measure_id != requested_measure:
        return (
            EvidenceBundle(
                status=SystemStatus.INVALID_RESULT,
                error_message=(
                    f"Measure mismatch detected: user requested {requested_measure}, "
                    f"but query plan targeted {plan.measure_id}."
                ),
                validation_events=["MEASURE_MISMATCH_REJECTED"],
                retrieval_function=result.function_name,
            ),
            0,
            0,
        )

    if not result.records:
        return (
            EvidenceBundle(
                status=SystemStatus.NO_DATA,
                validation_events=["ZERO_MATCHING_OBSERVATIONS"],
                retrieval_function=result.function_name,
            ),
            0,
            0,
        )

    deduped: dict[tuple[str, str, str, str, str], EvidenceRecord] = {}
    missing_value_count = 0
    identical_duplicate_count = 0

    for rec in result.records:
        filter_err = _validate_filter_match(plan, rec)
        if filter_err:
            return (
                EvidenceBundle(
                    status=SystemStatus.INVALID_RESULT,
                    error_message=filter_err,
                    validation_events=["FILTER_MISMATCH_REJECTED"],
                    retrieval_function=result.function_name,
                ),
                missing_value_count,
                identical_duplicate_count,
            )

        if plan.measure_id and rec.measure_id != plan.measure_id:
            return (
                EvidenceBundle(
                    status=SystemStatus.INVALID_RESULT,
                    error_message=f"Record measure mismatch: expected {plan.measure_id}, got {rec.measure_id}.",
                    validation_events=["RECORD_MEASURE_MISMATCH"],
                    retrieval_function=result.function_name,
                ),
                missing_value_count,
                identical_duplicate_count,
            )

        expected_unit = MEASURE_METADATA[rec.measure_id]["unit"]
        if rec.unit != expected_unit:
            return (
                EvidenceBundle(
                    status=SystemStatus.INVALID_RESULT,
                    error_message=f"Unit mismatch on {rec.observation_id}: expected '{expected_unit}', got '{rec.unit}'.",
                    validation_events=["UNIT_MISMATCH"],
                    retrieval_function=result.function_name,
                ),
                missing_value_count,
                identical_duplicate_count,
            )

        if not rec.source_file or not rec.observation_id:
            return (
                EvidenceBundle(
                    status=SystemStatus.INVALID_RESULT,
                    error_message="Missing source provenance metadata on retrieved observation.",
                    validation_events=["PROVENANCE_MISSING"],
                    retrieval_function=result.function_name,
                ),
                missing_value_count,
                identical_duplicate_count,
            )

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
                return (
                    EvidenceBundle(
                        status=SystemStatus.INVALID_RESULT,
                        records=[existing, rec],
                        error_message=(
                            f"Conflicting duplicate records found for {biz_key}: "
                            f"{existing.value} vs {rec.value}."
                        ),
                        validation_events=["CONFLICTING_DUPLICATE_RECORDS"],
                        retrieval_function=result.function_name,
                    ),
                    missing_value_count,
                    identical_duplicate_count,
                )
            identical_duplicate_count += 1
            if "DEDUPLICATED_IDENTICAL_RECORDS" not in events:
                events.append("DEDUPLICATED_IDENTICAL_RECORDS")
            continue

        if rec.value is None:
            missing_value_count += 1
            if "MISSING_NUMERICAL_VALUES_DETECTED" not in events:
                events.append("MISSING_NUMERICAL_VALUES_DETECTED")
            continue

        deduped[biz_key] = rec

    valid_records = list(deduped.values())
    if not valid_records:
        return (
            EvidenceBundle(
                status=SystemStatus.INVALID_RESULT,
                error_message="All matching CPI observations have missing numerical values.",
                validation_events=["MISSING_NUMERICAL_VALUE"],
                retrieval_function=result.function_name,
            ),
            missing_value_count,
            identical_duplicate_count,
        )

    events.append("ANALYTICAL_EVIDENCE_VALIDATED")
    return (
        EvidenceBundle(
            status=SystemStatus.VALID,
            records=valid_records,
            validation_events=events,
            retrieval_function=result.function_name,
        ),
        missing_value_count,
        identical_duplicate_count,
    )


def detect_component_overlap(classification_codes: list[str], target_code: Optional[str]) -> tuple[bool, Optional[str]]:
    """Detect whether explanatory CPI categories are mathematically part of the target CPI basket."""
    if not target_code:
        return False, None
    others = [c for c in classification_codes if c != target_code]
    if target_code == "CPI_GENERAL" and any(c == "01" or c.startswith("01.") for c in others):
        return (
            True,
            "Food and beverages (01) and its sub-categories are direct weighted components of the CPI (General) basket. "
            "Part of any statistical association arises mechanically from index construction rather than independent causation.",
        )
    # Hierarchical parent-child overlap inside COICOP (e.g., 01.1 vs 01)
    for code in others:
        if code.startswith(f"{target_code}.") or target_code.startswith(f"{code}."):
            return (
                True,
                f"Category '{code}' and '{target_code}' share a parent-child aggregation relationship in the COICOP hierarchy; "
                "correlations reflect accounting overlap in addition to price co-movement.",
            )
    return False, None


def assess_data_and_causal_feasibility(
    *,
    analysis_kind: str,
    aligned_periods: list[str],
    series_names: list[str],
    classification_codes: list[str],
    target_code: Optional[str],
    missing_value_count: int,
    duplicate_count: int,
    measures_present: set[str],
    analytical_subtype: Optional[str] = None,
) -> FeasibilityCheckResult:
    """Evaluate sample size, gaps, mathematical dependence, confounders, and causal identification."""
    n_obs = len(aligned_periods)
    missing_months = _missing_months_in_range(aligned_periods)
    compatible_measures = len(measures_present) <= 1

    overlap_detected, overlap_note = detect_component_overlap(classification_codes, target_code)

    missing_confounders = [
        "Non-food CPI divisions (Housing, Fuel & Light, Transport, Core CPI) absent from dataset",
        "Macroeconomic & supply drivers (agricultural output, rainfall, global commodity prices, wages, RBI policy rates)",
        "Official CPI basket item weights over time",
    ]

    blocking_reasons: list[str] = []
    required_data: list[str] = []
    warnings: list[str] = []

    if not compatible_measures:
        blocking_reasons.append("Incompatible measurement units across selected series.")

    if missing_value_count > 0:
        warnings.append(f"{missing_value_count} observation(s) with missing numerical values were excluded (never set to zero).")
    if duplicate_count > 0:
        warnings.append(f"{duplicate_count} identical duplicate observation(s) were deduplicated prior to analysis.")
    if missing_months:
        warnings.append(f"Gaps detected in monthly sequence: {', '.join(missing_months)}.")
    if overlap_detected and overlap_note:
        warnings.append(overlap_note)

    feasible_stats = compatible_measures

    if analysis_kind == "FORECASTING":
        feasible_stats = False
        blocking_reasons.append(
            f"Only {n_obs} monthly observation(s) are available ({aligned_periods[0] if aligned_periods else 'none'} "
            f"to {aligned_periods[-1] if aligned_periods else 'none'}). Forecasting requires at least {MIN_OBSERVATIONS_FORECAST} months "
            "to capture a full 12-month seasonal cycle and perform out-of-sample holdout validation."
        )
        required_data.append("At least 24 consecutive monthly CPI observations (spanning >= 2 annual cycles)")
        required_data.append("External leading macroeconomic indicators for structural forecasting")
    elif analytical_subtype == "single_period_why":
        feasible_stats = False
        blocking_reasons.append(
            "Attribution of a single-month CPI movement requires non-CPI explanatory drivers (weather/rainfall, "
            "wholesale arrival shocks, fuel/logistics costs, or policy changes) that are absent from MoSPI CPI index tables."
        )
        required_data.extend(missing_confounders)
    elif analysis_kind == "TIME_SERIES_ANALYSIS":
        if n_obs < MIN_OBSERVATIONS_TIME_SERIES:
            feasible_stats = False
            blocking_reasons.append(
                f"Insufficient aligned monthly observations ({n_obs}) for lag/time-series analysis "
                f"(minimum {MIN_OBSERVATIONS_TIME_SERIES} months required)."
            )
            required_data.append(f"At least {MIN_OBSERVATIONS_TIME_SERIES}–24 contiguous monthly paired observations")
        elif n_obs < 24:
            warnings.append(
                f"Short time-series window (N={n_obs} months); lag correlations and stationarity diagnostics have low statistical power."
            )
    elif analysis_kind in ("REGRESSION_OR_RELATIONSHIP", "CAUSAL_INFERENCE"):
        if len(series_names) < 2 and analytical_subtype not in ("strongest_category", "factor_attribution"):
            feasible_stats = False
            blocking_reasons.append("At least two aligned comparison/regression series are required.")
        elif n_obs < MIN_OBSERVATIONS_REGRESSION:
            feasible_stats = False
            blocking_reasons.append(
                f"Insufficient aligned monthly observations (N={n_obs}) for reliable statistical estimation "
                f"(minimum {MIN_OBSERVATIONS_REGRESSION} paired observations required)."
            )
            required_data.append(f"Extended historical series (>= {MIN_OBSERVATIONS_REGRESSION} paired monthly observations; >= 24 recommended)")
        elif n_obs < 15:
            warnings.append(
                f"Small sample size (N={n_obs} months); regression p-values and confidence intervals are sensitive to short-horizon trends."
            )

    # Causal inference identification check (DiD / ITS / IV)
    causal_reason = (
        "No valid causal identification strategy is satisfied: the dataset is a short observational panel (max 10 months) "
        "without exogenous policy interventions (for Interrupted Time Series) or unconfounded treatment/control assignment "
        "(for Difference-in-Differences), and omits key macroeconomic confounders."
    )
    if analysis_kind == "CAUSAL_INFERENCE":
        required_data.extend(missing_confounders)

    return FeasibilityCheckResult(
        feasible_for_statistics=feasible_stats,
        feasible_for_causation=False,
        observation_count=n_obs,
        period_coverage=[aligned_periods[0], aligned_periods[-1]] if aligned_periods else [],
        missing_periods=missing_months,
        missing_value_count=missing_value_count,
        duplicate_count=duplicate_count,
        compatible_measures=compatible_measures,
        component_overlap_detected=overlap_detected,
        component_overlap_note=overlap_note,
        missing_confounders=missing_confounders,
        identification_strategy_available=False,
        blocking_reasons=blocking_reasons or ([causal_reason] if analysis_kind == "CAUSAL_INFERENCE" else []),
        required_data_notes=list(dict.fromkeys(required_data)),
        warnings=warnings,
    )


def _has_invalid_float(values: list[float | None]) -> bool:
    for v in values:
        if v is not None and (math.isnan(v) or math.isinf(v)):
            return True
    return False


def validate_analytical_result(result: AnalyticalResult) -> tuple[bool, list[str]]:
    """Verify final analytical payload obeys non-fabrication, anti-causation, and precision guardrails."""
    errors: list[str] = []

    if result.causation_established and (
        not result.feasibility.feasible_for_causation or not result.feasibility.identification_strategy_available
    ):
        errors.append("Causal effect cannot be claimed without an identified and feasible causal strategy.")

    if not result.feasibility.feasible_for_statistics:
        if result.regression is not None or result.time_series is not None or result.sector_behavior is not None:
            errors.append("Statistical estimates must not be populated when data feasibility failed.")

    if result.regression is not None:
        r = result.regression
        nums: list[float | None] = (
            list(r.slope_coefficients.values())
            + [r.intercept, r.r_squared, r.adjusted_r_squared, r.pearson_r, r.spearman_rho, r.residual_std_error, r.durbin_watson]
            + list(r.p_values.values())
        )
        if _has_invalid_float(nums):
            errors.append("Non-finite numerical value detected in regression metrics.")

    if result.sector_behavior is not None:
        sb = result.sector_behavior
        if _has_invalid_float([sb.rural_mean, sb.urban_mean, sb.correlation, sb.paired_t_stat, sb.paired_p_value]):
            errors.append("Non-finite numerical value detected in sector behavior analysis.")

    if result.feasibility.component_overlap_detected:
        overlap_mentioned = any("component" in lim.lower() or "basket" in lim.lower() for lim in result.limitations)
        if not overlap_mentioned:
            errors.append("Component overlap limitation must be disclosed when dependent CPI series are analyzed.")

    if result.weighted_cpi is not None and result.causation_established:
        errors.append("Weighted CPI accounting decomposition cannot be reported as proven causation.")

    return len(errors) == 0, errors


def check_causal_phrasing_safety(answer_text: str, *, causation_established: bool) -> tuple[bool, Optional[str]]:
    """Guardrail verifying non-causal analyses never state causal proof in prose."""
    if causation_established:
        return True, None
    forbidden_causal_claims = (
        "proves that",
        "causes overall inflation to",
        "caused overall cpi inflation to",
        "causal effect is confirmed",
        "definitively drives",
    )
    lower = answer_text.lower()
    for phrase in forbidden_causal_claims:
        if phrase in lower:
            return False, f"Disallowed causal claim '{phrase}' found when causation_established=False."
    return True, None
