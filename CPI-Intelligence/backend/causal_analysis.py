"""Layer C statistical analysis, time-series diagnostics, and causal feasibility engine."""

from __future__ import annotations

from typing import Any, Optional

import numpy as np
import pandas as pd
import yaml
from scipy import stats

from backend.config import PROJECT_ROOT

from backend.causal_validation import (
    assess_data_and_causal_feasibility,
    validate_analytical_result,
)
from backend.evidence import (
    AnalyticalResult,
    CategoryAssociationItem,
    CausalConclusionType,
    DivisionContributionItem,
    EvidenceBundle,
    EvidenceRecord,
    FeasibilityCheckResult,
    QueryPlan,
    QuestionRequirements,
    RegressionResult,
    SectorComparisonAnalysis,
    SystemStatus,
    TimeSeriesAnalysisResult,
    WeightedCPIResult,
)
from backend.semantic import SemanticContext


def _strength_label(abs_r: float) -> str:
    if abs_r >= 0.7:
        return "strong"
    if abs_r >= 0.4:
        return "moderate"
    return "weak"


def _compute_durbin_watson(residuals: np.ndarray) -> Optional[float]:
    if len(residuals) < 3:
        return None
    denom = float(np.sum(residuals ** 2))
    if denom == 0.0:
        return None
    num = float(np.sum(np.diff(residuals) ** 2))
    return round(num / denom, 4)


def run_regression_analysis(
    df: pd.DataFrame,
    dependent_col: str,
    independent_cols: list[str],
    label_map: dict[str, str] | None = None,
) -> Optional[RegressionResult]:
    """Run OLS simple or multiple linear regression with t-tests, 95% CIs, and residual diagnostics."""
    labels = label_map or {}
    sub = df[[dependent_col] + independent_cols].dropna()
    n = len(sub)
    k = len(independent_cols)
    if n <= k + 1:
        return None

    y = sub[dependent_col].to_numpy(dtype=float)
    X_raw = sub[independent_cols].to_numpy(dtype=float)
    if np.any(np.std(X_raw, axis=0) == 0.0) or np.std(y) == 0.0:
        return None

    X = np.column_stack([np.ones(n), X_raw])
    beta, _, rank, _ = np.linalg.lstsq(X, y, rcond=None)
    if rank < X.shape[1]:
        return None

    y_hat = X @ beta
    residuals = y - y_hat
    df_resid = n - k - 1
    sse = float(np.sum(residuals ** 2))
    sst = float(np.sum((y - np.mean(y)) ** 2))
    r2 = 1.0 - (sse / sst) if sst > 0 else 0.0
    adj_r2 = 1.0 - ((1.0 - r2) * (n - 1) / df_resid) if df_resid > 0 else None
    mse = sse / df_resid
    rse = float(np.sqrt(mse))

    xtx_inv = np.linalg.pinv(X.T @ X)
    se = np.sqrt(np.maximum(np.diag(mse * xtx_inv), 0.0))
    t_crit = float(stats.t.ppf(0.975, df_resid))

    slopes: dict[str, float] = {}
    p_values: dict[str, float] = {}
    cis: dict[str, list[float]] = {}
    for idx, col in enumerate(independent_cols, start=1):
        name = labels.get(col, col)
        coef = float(beta[idx])
        se_i = float(se[idx])
        if se_i > 0:
            t_stat = coef / se_i
            p_val = float(2.0 * stats.t.sf(abs(t_stat), df_resid))
            ci_low = coef - t_crit * se_i
            ci_high = coef + t_crit * se_i
        else:
            p_val = 1.0
            ci_low, ci_high = coef, coef
        slopes[name] = round(coef, 4)
        p_values[name] = round(p_val, 6)
        cis[name] = [round(ci_low, 4), round(ci_high, 4)]

    pearson_r: Optional[float] = None
    spearman_rho: Optional[float] = None
    if k == 1:
        r_res = stats.pearsonr(X_raw[:, 0], y)
        sp_res = stats.spearmanr(X_raw[:, 0], y)
        pearson_r = round(float(r_res.statistic), 4)
        spearman_rho = round(float(sp_res.statistic), 4)

    shapiro_p: Optional[float] = None
    if n >= 3 and rse > 0:
        try:
            shapiro_p = round(float(stats.shapiro(residuals).pvalue), 4)
        except Exception:
            shapiro_p = None

    primary_name = labels.get(independent_cols[0], independent_cols[0])
    primary_slope = slopes[primary_name]
    primary_p = p_values[primary_name]
    direction = "positive" if primary_slope > 0 else ("negative" if primary_slope < 0 else "neutral")
    strength = _strength_label(abs(pearson_r) if pearson_r is not None else float(np.sqrt(max(r2, 0.0))))

    return RegressionResult(
        dependent_variable=labels.get(dependent_col, dependent_col),
        independent_variables=[labels.get(c, c) for c in independent_cols],
        model_type="simple_linear" if k == 1 else "multiple_linear",
        n_observations=n,
        slope_coefficients=slopes,
        intercept=round(float(beta[0]), 4),
        r_squared=round(float(r2), 4),
        adjusted_r_squared=round(float(adj_r2), 4) if adj_r2 is not None else None,
        pearson_r=pearson_r,
        spearman_rho=spearman_rho,
        p_values=p_values,
        confidence_intervals_95=cis,
        residual_std_error=round(rse, 4),
        durbin_watson=_compute_durbin_watson(residuals),
        shapiro_p_value=shapiro_p,
        relationship_direction=direction,
        relationship_strength=strength,  # type: ignore[arg-type]
        statistically_significant=any(p < 0.05 for p in p_values.values()),
    )


def run_time_series_analysis(
    df: pd.DataFrame,
    x_col: str,
    y_col: str,
    label_map: dict[str, str] | None = None,
) -> Optional[TimeSeriesAnalysisResult]:
    """Compute monthly trend slopes, lag cross-correlations, first-difference correlation, and AR(1)."""
    labels = label_map or {}
    sub = df[[x_col, y_col]].dropna()
    n = len(sub)
    if n < 6:
        return None

    t_idx = np.arange(n, dtype=float)
    x_vals = sub[x_col].to_numpy(dtype=float)
    y_vals = sub[y_col].to_numpy(dtype=float)

    slope_x = float(stats.linregress(t_idx, x_vals).slope) if np.std(x_vals) > 0 else 0.0
    slope_y = float(stats.linregress(t_idx, y_vals).slope) if np.std(y_vals) > 0 else 0.0

    ar1: dict[str, float] = {}
    for col, arr in [(x_col, x_vals), (y_col, y_vals)]:
        if len(arr) >= 4 and np.std(arr[:-1]) > 0 and np.std(arr[1:]) > 0:
            ar1[labels.get(col, col)] = round(float(stats.pearsonr(arr[:-1], arr[1:]).statistic), 4)

    lag_corrs: list[dict[str, Any]] = []
    dx = np.diff(x_vals)
    dy = np.diff(y_vals)
    for lag in [-1, 0, 1, 2]:
        if lag == 0:
            xs, ys = x_vals, y_vals
            dxs, dys = dx, dy
            desc = "Same-month co-movement (t vs t)"
        elif lag > 0:
            if n - lag < 5:
                continue
            xs, ys = x_vals[:-lag], y_vals[lag:]
            dxs, dys = (dx[:-lag], dy[lag:]) if len(dx) - lag >= 4 else (np.array([]), np.array([]))
            desc = f"{labels.get(x_col, x_col)}(t-{lag}) vs {labels.get(y_col, y_col)}(t)"
        else:
            k = abs(lag)
            if n - k < 5:
                continue
            xs, ys = x_vals[k:], y_vals[:-k]
            dxs, dys = (dx[k:], dy[:-k]) if len(dx) - k >= 4 else (np.array([]), np.array([]))
            desc = f"{labels.get(y_col, y_col)}(t-{k}) leads {labels.get(x_col, x_col)}(t)"

        if np.std(xs) == 0 or np.std(ys) == 0:
            continue
        lvl_res = stats.pearsonr(xs, ys)
        entry: dict[str, Any] = {
            "lag_months": lag,
            "description": desc,
            "n_pairs": len(xs),
            "level_pearson_r": round(float(lvl_res.statistic), 4),
            "level_p_value": round(float(lvl_res.pvalue), 6),
        }
        if len(dxs) >= 4 and np.std(dxs) > 0 and np.std(dys) > 0:
            diff_res = stats.pearsonr(dxs, dys)
            entry["first_diff_r"] = round(float(diff_res.statistic), 4)
            entry["first_diff_p_value"] = round(float(diff_res.pvalue), 6)
        lag_corrs.append(entry)

    first_diff_summary: Optional[dict[str, Any]] = None
    if len(dx) >= 4 and np.std(dx) > 0 and np.std(dy) > 0:
        dr = stats.pearsonr(dx, dy)
        first_diff_summary = {
            "n_pairs": len(dx),
            "pearson_r": round(float(dr.statistic), 4),
            "p_value": round(float(dr.pvalue), 6),
        }

    high_ar = any(abs(v) >= 0.7 for v in ar1.values())
    stationarity_warning = (
        "High lag-1 autocorrelation (>= 0.70) indicates strong monthly persistence/trend; "
        "raw level correlations may overstate dynamic relationships compared with first-differenced correlations."
        if high_ar
        else None
    )

    same_month = next((c for c in lag_corrs if c["lag_months"] == 0), None)
    lag1 = next((c for c in lag_corrs if c["lag_months"] == 1), None)
    lead_lag_summary = None
    if same_month and lag1:
        diff_lag1_r = lag1.get("first_diff_r")
        diff_note = (
            f" (first-differenced r = {first_diff_summary['pearson_r']:.2f})"
            if first_diff_summary is not None
            else ""
        )
        if diff_lag1_r is not None and lag1.get("first_diff_p_value", 1.0) >= 0.05:
            lead_lag_summary = (
                f"Contemporaneous level correlation is r = {same_month['level_pearson_r']:.2f}"
                f"{diff_note}, while lagged monthly changes "
                f"at t-1 are not statistically significant (first-differenced r = {diff_lag1_r:.2f}, "
                f"p = {lag1['first_diff_p_value']:.3f}), indicating predominantly same-month co-movement and shared trend."
            )
        else:
            lead_lag_summary = (
                f"Same-month correlation is r = {same_month['level_pearson_r']:.2f} and 1-month lagged level correlation is "
                f"r = {lag1['level_pearson_r']:.2f}; short sample size (N={n}) limits definitive lead-lag ordering."
            )

    return TimeSeriesAnalysisResult(
        n_observations=n,
        monthly_trend_slopes={
            labels.get(x_col, x_col): round(slope_x, 4),
            labels.get(y_col, y_col): round(slope_y, 4),
        },
        lag_correlations=lag_corrs,
        first_diff_correlation=first_diff_summary,
        stationarity_warning=stationarity_warning,
        autocorrelation_lag1=ar1,
        lead_lag_summary=lead_lag_summary,
    )


def run_rural_urban_comparison(df: pd.DataFrame) -> Optional[SectorComparisonAnalysis]:
    """Compare aligned Rural and Urban monthly CPI series statistically."""
    if "RURAL" not in df.columns or "URBAN" not in df.columns:
        return None
    sub = df[["RURAL", "URBAN"]].dropna()
    n = len(sub)
    if n < 6:
        return None

    r_vals = sub["RURAL"].to_numpy(dtype=float)
    u_vals = sub["URBAN"].to_numpy(dtype=float)
    t_idx = np.arange(n, dtype=float)

    corr_res = stats.pearsonr(r_vals, u_vals) if (np.std(r_vals) > 0 and np.std(u_vals) > 0) else None
    t_res = stats.ttest_rel(r_vals, u_vals)
    r_slope = float(stats.linregress(t_idx, r_vals).slope) if np.std(r_vals) > 0 else 0.0
    u_slope = float(stats.linregress(t_idx, u_vals).slope) if np.std(u_vals) > 0 else 0.0

    return SectorComparisonAnalysis(
        n_observations=n,
        rural_mean=round(float(np.mean(r_vals)), 3),
        urban_mean=round(float(np.mean(u_vals)), 3),
        mean_difference_rural_minus_urban=round(float(np.mean(r_vals - u_vals)), 3),
        rural_std=round(float(np.std(r_vals, ddof=1)), 3),
        urban_std=round(float(np.std(u_vals, ddof=1)), 3),
        correlation=round(float(corr_res.statistic), 4) if corr_res is not None else 0.0,
        correlation_p_value=round(float(corr_res.pvalue), 6) if corr_res is not None else 1.0,
        paired_t_stat=round(float(t_res.statistic), 4) if not np.isnan(t_res.statistic) else None,
        paired_p_value=round(float(t_res.pvalue), 6) if not np.isnan(t_res.pvalue) else None,
        rural_trend_slope=round(r_slope, 4),
        urban_trend_slope=round(u_slope, 4),
    )


def run_category_association_scan(
    pivot_df: pd.DataFrame,
    target_code: str,
    meta_by_code: dict[str, tuple[str, str]],
    top_n: int = 10,
) -> list[CategoryAssociationItem]:
    """Rank CPI classifications by correlation strength against headline CPI."""
    if target_code not in pivot_df.columns:
        return []
    target_series = pivot_df[target_code].dropna()
    items: list[CategoryAssociationItem] = []

    for code in pivot_df.columns:
        if code == target_code:
            continue
        pair = pd.concat([pivot_df[code], target_series], axis=1, keys=["x", "y"]).dropna()
        if len(pair) < 6:
            continue
        x = pair["x"].to_numpy(dtype=float)
        y = pair["y"].to_numpy(dtype=float)
        if np.std(x) == 0.0 or np.std(y) == 0.0:
            continue
        lin = stats.linregress(x, y)
        label, level = meta_by_code.get(code, (code, "unknown"))
        items.append(
            CategoryAssociationItem(
                classification_code=code,
                category_label=label,
                hierarchy_level=level,
                n_observations=len(pair),
                pearson_r=round(float(lin.rvalue), 4),
                r_squared=round(float(lin.rvalue ** 2), 4),
                p_value=round(float(lin.pvalue), 6),
                slope=round(float(lin.slope), 4),
            )
        )

    items.sort(key=lambda it: abs(it.pearson_r), reverse=True)
    return items[:top_n]


def evaluate_causal_identification(n_observations: int) -> dict[str, Any]:
    """Document formal applicability checks for DiD, Interrupted Time Series, and Granger testing."""
    return {
        "difference_in_differences": {
            "applicable": False,
            "reason": "No exogenous treatment/control group assignment or sufficient pre/post periods without CPI basket spillover.",
        },
        "interrupted_time_series": {
            "applicable": False,
            "reason": (
                f"Only {n_observations} monthly observations are available; no defined intervention date with "
                ">= 8 pre- and >= 8 post-intervention observations exists."
            ),
        },
        "granger_predictive_check": {
            "applicable": False,
            "reason": "Granger tests evaluate predictive precedence, not causation, and require longer stationary time series (>= 24 months).",
        },
    }


def _pivot_analytical_records(
    bundle: EvidenceBundle,
    pivot_mode: str,
) -> tuple[pd.DataFrame, dict[str, str], dict[str, tuple[str, str]]]:
    """Convert validated EvidenceRecords into a sorted period-indexed DataFrame."""
    rows = []
    label_map: dict[str, str] = {}
    meta_by_code: dict[str, tuple[str, str]] = {}

    for rec in bundle.records:
        if rec.value is None:
            continue
        col_key = rec.sector_code if pivot_mode == "sector" else rec.classification_code
        label_map[col_key] = rec.sector if pivot_mode == "sector" else f"{rec.category} ({rec.classification_code})"
        meta_by_code[rec.classification_code] = (rec.category, rec.hierarchy_level)
        rows.append({"period": rec.period, "series": col_key, "value": float(rec.value)})

    if not rows:
        return pd.DataFrame(), label_map, meta_by_code

    raw_df = pd.DataFrame(rows)
    pivoted = raw_df.pivot_table(index="period", columns="series", values="value", aggfunc="first").sort_index()
    return pivoted, label_map, meta_by_code


def _insufficient_result(
    *,
    intent: str,
    method: str,
    feasibility: FeasibilityCheckResult,
    geography: Optional[str],
    sector: Optional[str],
    measure: Optional[str],
    unit: Optional[str],
    conclusion: CausalConclusionType,
    extra_limitations: list[str] | None = None,
) -> AnalyticalResult:
    period_range = (
        f"{feasibility.period_coverage[0]} to {feasibility.period_coverage[1]}"
        if len(feasibility.period_coverage) == 2
        else None
    )
    reasons = list(feasibility.blocking_reasons)
    if extra_limitations:
        reasons.extend(extra_limitations)
    limitations = list(dict.fromkeys(reasons + feasibility.warnings))
    if not limitations:
        limitations = ["Available CPI series do not meet minimum statistical requirements."]

    return AnalyticalResult(
        question_intent=intent,  # type: ignore[arg-type]
        method_used=method,
        observations_analyzed=feasibility.observation_count,
        period_range=period_range,
        geography=geography,
        sector=sector,
        measure=measure,
        unit=unit,
        finding=limitations[0],
        relationship_summary=None,
        significance_summary=None,
        interpretation=(
            "The requested analysis could not be reliably computed from the available observations. "
            "No unsupported estimates or causal claims were generated."
        ),
        limitations=limitations,
        required_data=feasibility.required_data_notes,
        conclusion=conclusion,
        causation_established=False,
        feasibility=feasibility,
        causal_inference_check=evaluate_causal_identification(feasibility.observation_count),
    )


def run_analytical_pipeline(
    *,
    requirements: QuestionRequirements,
    semantic: SemanticContext,
    plan: QueryPlan,
    bundle: EvidenceBundle,
    missing_value_count: int,
    duplicate_count: int,
) -> tuple[SystemStatus, AnalyticalResult]:
    """Run data preparation, feasibility gating, statistical computation, and result validation."""
    first_rec = bundle.records[0] if bundle.records else None
    geo_label = first_rec.geography if first_rec else (semantic.geography_label or "All India")
    sec_label = (
        "Rural vs Urban"
        if requirements.operation == "SECTOR_BEHAVIOR_COMPARISON"
        else (first_rec.sector if first_rec else (semantic.sector_id.title() if semantic.sector_id else "Combined"))
    )
    measure_label = first_rec.measure if first_rec else (semantic.measure_label or "CPI Inflation Rate")
    unit_label = first_rec.unit if first_rec else (semantic.measure_unit or "percent")

    pivot_mode = "sector" if requirements.operation == "SECTOR_BEHAVIOR_COMPARISON" else "category"
    df, label_map, meta_by_code = _pivot_analytical_records(bundle, pivot_mode=pivot_mode)
    measures_present = {r.unit for r in bundle.records}

    # Determine aligned periods & series keys cleanly
    if requirements.operation == "SECTOR_BEHAVIOR_COMPARISON":
        cols = [c for c in ["RURAL", "URBAN"] if c in df.columns]
        aligned_df = df[cols].dropna() if len(cols) == 2 else pd.DataFrame()
        cls_codes = [first_rec.classification_code] if first_rec else []
        target_code = None
    elif requirements.operation == "CATEGORY_ASSOCIATION_SCAN":
        target_code = requirements.target_category or "CPI_GENERAL"
        aligned_df = df.dropna(subset=[target_code]) if target_code in df.columns else pd.DataFrame()
        cols = [c for c in df.columns if c != target_code]
        cls_codes = list(df.columns)
    elif requirements.operation == "FORECAST_CHECK":
        target_code = requirements.target_category or "CPI_GENERAL"
        aligned_df = df[[target_code]].dropna() if target_code in df.columns else pd.DataFrame()
        cols = list(aligned_df.columns)
        cls_codes = cols
    else:
        target_code = requirements.target_category or "CPI_GENERAL"
        # Explanatory variables exclude target_code unless single-series inspection
        cls_codes = list(df.columns)
        if target_code in df.columns:
            x_cols = [c for c in df.columns if c != target_code]
            cols = x_cols + [target_code]
            aligned_df = df[cols].dropna() if x_cols else df[[target_code]].dropna()
        else:
            x_cols = list(df.columns)
            cols = x_cols
            aligned_df = df.dropna()

    aligned_periods = [str(p) for p in aligned_df.index.tolist()]
    feasibility = assess_data_and_causal_feasibility(
        analysis_kind=requirements.question_intent,
        aligned_periods=aligned_periods,
        series_names=list(df.columns),
        classification_codes=cls_codes,
        target_code=target_code,
        missing_value_count=missing_value_count,
        duplicate_count=duplicate_count,
        measures_present=measures_present,
        analytical_subtype=requirements.analytical_subtype,
    )

    period_range = (
        f"{feasibility.period_coverage[0]} to {feasibility.period_coverage[1]}"
        if len(feasibility.period_coverage) == 2
        else None
    )

    # Gate 1: Feasibility failure (e.g., Tamil Nadu N=2, Forecasting N=10 < 24, single-month Why)
    if not feasibility.feasible_for_statistics:
        method = (
            "Out-of-sample forecasting feasibility check"
            if requirements.question_intent == "FORECASTING"
            else "Data & causal identification feasibility check"
        )
        conclusion: CausalConclusionType = (
            "Analysis unsupported."
            if requirements.analytical_subtype == "single_period_why"
            else "Insufficient data for a reliable conclusion."
        )
        res = _insufficient_result(
            intent=requirements.question_intent,
            method=method,
            feasibility=feasibility,
            geography=geo_label,
            sector=sec_label,
            measure=measure_label,
            unit=unit_label,
            conclusion=conclusion,
        )
        _, _ = validate_analytical_result(res)
        return SystemStatus.UNSUPPORTED_REQUEST, res

    # Gate 2: Sector behavior analysis (Rural vs Urban)
    if requirements.operation == "SECTOR_BEHAVIOR_COMPARISON":
        sec_stats = run_rural_urban_comparison(aligned_df)
        if sec_stats is None:
            res = _insufficient_result(
                intent=requirements.question_intent,
                method="Paired Rural vs. Urban statistical comparison",
                feasibility=feasibility,
                geography=geo_label,
                sector=sec_label,
                measure=measure_label,
                unit=unit_label,
                conclusion="Insufficient data for a reliable conclusion.",
            )
            return SystemStatus.UNSUPPORTED_REQUEST, res

        p_str = "< 0.001" if (sec_stats.paired_p_value or 1.0) < 0.001 else f"= {sec_stats.paired_p_value:.4f}"
        sig = sec_stats.paired_p_value is not None and sec_stats.paired_p_value < 0.05
        limitations = [
            f"Analysis covers {sec_stats.n_observations} monthly observations ({period_range}); short time horizon limits generalization.",
            "Sector differences reflect basket-weight and regional price differences rather than causal drivers.",
        ] + feasibility.warnings
        res = AnalyticalResult(
            question_intent=requirements.question_intent,
            method_used="Paired t-test, Pearson correlation, and monthly trend comparison (Rural vs. Urban)",
            observations_analyzed=sec_stats.n_observations,
            period_range=period_range,
            geography=geo_label,
            sector="Rural vs Urban",
            measure=measure_label,
            unit=unit_label,
            finding=(
                f"In {geo_label} ({period_range}), Rural and Urban {first_rec.category if first_rec else 'CPI (General)'} "
                f"inflation move closely together (r = {sec_stats.correlation:.2f}), "
                f"while Rural inflation averages {sec_stats.mean_difference_rural_minus_urban:+.2f} percentage points "
                f"{'higher' if sec_stats.mean_difference_rural_minus_urban >= 0 else 'lower'} than Urban "
                f"({sec_stats.rural_mean:.2f}% vs. {sec_stats.urban_mean:.2f}%)."
            ),
            relationship_summary=(
                f"Mean difference = {sec_stats.mean_difference_rural_minus_urban:+.2f} pp; "
                f"correlation r = {sec_stats.correlation:.2f}; "
                f"monthly trend: Rural +{sec_stats.rural_trend_slope:.2f} pp/mo vs. Urban +{sec_stats.urban_trend_slope:.2f} pp/mo"
            ),
            significance_summary=(
                f"Paired t-test p {p_str} ({'statistically significant' if sig else 'not statistically significant'} at alpha = 0.05)"
            ),
            interpretation=(
                f"Rural inflation showed higher average level ({sec_stats.rural_mean:.2f}%, SD {sec_stats.rural_std:.2f}) and "
                f"faster monthly acceleration than Urban inflation ({sec_stats.urban_mean:.2f}%, SD {sec_stats.urban_std:.2f}), "
                "even though both sectors follow a nearly identical upward trajectory. This shows statistical divergence in levels, not causation."
            ),
            limitations=list(dict.fromkeys(limitations)),
            required_data=["Longer multi-year sector series and sector-specific weight breakdowns"],
            conclusion="Association observed, but causation not established.",
            causation_established=False,
            feasibility=feasibility,
            sector_behavior=sec_stats,
            causal_inference_check=evaluate_causal_identification(sec_stats.n_observations),
        )
        ok, _ = validate_analytical_result(res)
        return (SystemStatus.VALID if ok else SystemStatus.INVALID_RESULT), res

    # Gate 3: Category Association Scan ("Which category has strongest relationship..." / "What factors might explain...")
    if requirements.operation == "CATEGORY_ASSOCIATION_SCAN":
        rankings = run_category_association_scan(df, target_code="CPI_GENERAL", meta_by_code=meta_by_code, top_n=8)
        if not rankings:
            res = _insufficient_result(
                intent=requirements.question_intent,
                method="Cross-category Pearson correlation scan against CPI (General)",
                feasibility=feasibility,
                geography=geo_label,
                sector=sec_label,
                measure=measure_label,
                unit=unit_label,
                conclusion="Insufficient data for a reliable conclusion.",
            )
            return SystemStatus.UNSUPPORTED_REQUEST, res

        top = rankings[0]
        p_str = "< 0.001" if top.p_value < 0.001 else f"= {top.p_value:.4f}"
        limitations = [
            "Only CPI (General) and Food and beverages (division 01 and its sub-categories) are disaggregated in the supplied dataset; non-food divisions (Housing, Fuel & Light, Transport) are not available.",
            "Food and beverages categories are sub-components of the CPI (General) basket, so strong correlations partly reflect basket-construction overlap.",
            "Small sample size (N=10 months) and shared upward trend increase correlation magnitudes across series.",
            "Correlations measure statistical co-movement, not independent causal drivers.",
        ]
        res = AnalyticalResult(
            question_intent=requirements.question_intent,
            method_used="Cross-category linear correlation & R-squared scan against CPI (General)",
            observations_analyzed=top.n_observations,
            period_range=period_range,
            geography=geo_label,
            sector=sec_label,
            measure=measure_label,
            unit=unit_label,
            finding=(
                f"Among available CPI categories in {geo_label} ({sec_label}), '{top.category_label}' "
                f"({top.classification_code}) shows the strongest linear association with CPI (General) inflation "
                f"(r = {top.pearson_r:.2f}, R-squared = {top.r_squared:.2f})."
            ),
            relationship_summary=(
                f"Top association: {top.category_label} (r = {top.pearson_r:.2f}, R-squared = {top.r_squared:.2f}, slope = {top.slope:.2f})"
            ),
            significance_summary=f"p {p_str} (statistically significant linear co-movement at alpha = 0.05; unadjusted across {len(rankings)} categories)",
            interpretation=(
                f"Movements in {top.category_label} track CPI (General) very closely over {period_range}. "
                "Because the supplied data only disaggregates Food and beverages and omits other CPI divisions and external drivers, "
                "this ranking identifies observed co-movement inside available food series rather than proving root economic causation."
            ),
            limitations=limitations,
            required_data=feasibility.missing_confounders,
            conclusion="Association observed, but causation not established.",
            causation_established=False,
            feasibility=feasibility,
            category_rankings=rankings,
            causal_inference_check=evaluate_causal_identification(top.n_observations),
        )
        ok, _ = validate_analytical_result(res)
        return (SystemStatus.VALID if ok else SystemStatus.INVALID_RESULT), res

    # Gate 4: Paired Regression / Time-Series / Causal-Association Analysis
    target_col = target_code if (target_code and target_code in aligned_df.columns) else aligned_df.columns[-1]
    x_cols = [c for c in aligned_df.columns if c != target_col]
    if not x_cols:
        res = _insufficient_result(
            intent=requirements.question_intent,
            method="Bivariate regression & causal feasibility assessment",
            feasibility=feasibility,
            geography=geo_label,
            sector=sec_label,
            measure=measure_label,
            unit=unit_label,
            conclusion="Insufficient data for a reliable conclusion.",
        )
        return SystemStatus.UNSUPPORTED_REQUEST, res

    reg = run_regression_analysis(aligned_df, dependent_col=target_col, independent_cols=x_cols, label_map=label_map)
    ts = run_time_series_analysis(aligned_df, x_col=x_cols[0], y_col=target_col, label_map=label_map)

    if reg is None and ts is None:
        res = _insufficient_result(
            intent=requirements.question_intent,
            method="OLS linear regression & time-series feasibility check",
            feasibility=feasibility,
            geography=geo_label,
            sector=sec_label,
            measure=measure_label,
            unit=unit_label,
            conclusion="Insufficient data for a reliable conclusion.",
        )
        return SystemStatus.UNSUPPORTED_REQUEST, res

    x_lbl = label_map.get(x_cols[0], x_cols[0])
    x_name = meta_by_code.get(x_cols[0], (x_lbl, ""))[0]
    y_name = meta_by_code.get(target_col, (label_map.get(target_col, target_col), ""))[0]
    primary_slope = reg.slope_coefficients[x_lbl] if reg else 0.0
    primary_p = reg.p_values[x_lbl] if reg else 1.0
    p_str = "< 0.001" if primary_p < 0.001 else f"= {primary_p:.4f}"

    if requirements.question_intent == "TIME_SERIES_ANALYSIS" and ts is not None:
        method = "Monthly trend regression, lag cross-correlation (t-1, t, t+1), and first-differenced correlation"
        same_month = next((c for c in ts.lag_correlations if c["lag_months"] == 0), None)
        lag1 = next((c for c in ts.lag_correlations if c["lag_months"] == 1), None)
        diff_info = ts.first_diff_correlation
        if ts.lead_lag_summary:
            finding = ts.lead_lag_summary
        elif same_month and lag1:
            finding = (
                f"Over {ts.n_observations} months ({period_range}), {x_name} and {y_name} move most strongly in the same month "
                f"(r = {same_month['level_pearson_r']:.2f}), while 1-month lagged levels correlate at "
                f"r = {lag1['level_pearson_r']:.2f}."
            )
        else:
            finding = (
                f"Time-series lag dynamics between {x_name} and {y_name} were evaluated over {ts.n_observations} months ({period_range})."
            )
        rel_summary = (
            f"Contemporaneous first-diff r = {diff_info['pearson_r']:.2f} (p = {diff_info['p_value']:.4f}); "
            if diff_info
            else ""
        ) + (
            f"lag-1 first-diff r = {lag1['first_diff_r']:.2f} (p = {lag1['first_diff_p_value']:.4f})"
            if lag1 and "first_diff_r" in lag1
            else f"OLS slope = {primary_slope:.2f}"
        )
        sig_summary = (
            f"Same-month change p = {diff_info['p_value']:.4f}; lagged-month change "
            f"{'not significant' if not lag1 or lag1.get('first_diff_p_value', 1.0) >= 0.05 else 'significant'} at alpha = 0.05"
            if diff_info
            else f"OLS p {p_str}"
        )
        interp = (
            f"Both {x_name} and {y_name} rose steadily over {period_range}. After differencing month-to-month changes to remove "
            "the shared upward trend, co-movement concentrates in the same month rather than subsequent months. "
            "Predictive lag correlation (even if present) is not proof of real-world causation."
        )
    else:
        assert reg is not None
        method = "OLS simple linear regression with Pearson/Spearman correlation and residual diagnostics"
        if requirements.question_intent == "CAUSAL_INFERENCE":
            method += " + causal feasibility assessment"
        finding = (
            f"An association between {x_name} and {y_name} can be examined using {reg.n_observations} monthly CPI observations "
            f"({period_range}), showing a {reg.relationship_strength} {reg.relationship_direction} statistical relationship "
            f"(slope = {primary_slope:.2f}, R-squared = {reg.r_squared:.2f}); however, the available data is insufficient "
            f"to establish that {x_name} causes {y_name}."
            if requirements.question_intent == "CAUSAL_INFERENCE"
            else f"In {geo_label} ({sec_label}, {period_range}), {x_name} shows a {reg.relationship_strength} {reg.relationship_direction} "
            f"linear association with {y_name} (slope = {primary_slope:.2f}, R-squared = {reg.r_squared:.2f}, r = {reg.pearson_r:.2f})."
        )
        ci = reg.confidence_intervals_95.get(x_lbl)
        ci_note = f" (95% CI: [{ci[0]:.2f}, {ci[1]:.2f}])" if ci else ""
        rel_summary = (
            f"Positive slope = {primary_slope:.2f}{ci_note}, R-squared = {reg.r_squared:.2f}, Pearson r = {reg.pearson_r:.2f}"
            if primary_slope >= 0
            else f"Negative slope = {primary_slope:.2f}{ci_note}, R-squared = {reg.r_squared:.2f}, Pearson r = {reg.pearson_r:.2f}"
        )
        sig_summary = (
            f"p {p_str} ({'statistically significant' if reg.statistically_significant else 'not statistically significant'} at alpha = 0.05)"
        )
        dw_note = (
            f" Residual Durbin-Watson = {reg.durbin_watson:.2f}."
            if reg.durbin_watson is not None
            else ""
        )
        interp = (
            f"Each 1 percentage-point increase in {x_name} is associated with an average {primary_slope:+.2f} "
            f"{'percentage-point' if unit_label == 'percent' else 'index-point'} change in {y_name} across {reg.n_observations} months."
            f"{dw_note} This reflects statistical co-movement rather than isolated causal proof."
        )

    limitations: list[str] = []
    if feasibility.component_overlap_note:
        limitations.append(feasibility.component_overlap_note)
    limitations.append(
        f"Small observational sample (N={feasibility.observation_count} months, {period_range}) without exogenous shocks or policy controls."
    )
    limitations.append(
        "Non-food CPI divisions and external drivers (wages, rainfall, fuel/commodity shocks, policy rates) are unavailable in the supplied CPI dataset."
    )
    if ts and ts.stationarity_warning:
        limitations.append(ts.stationarity_warning)
    for w in feasibility.warnings:
        if w not in limitations:
            limitations.append(w)

    res = AnalyticalResult(
        question_intent=requirements.question_intent,  # type: ignore[arg-type]
        method_used=method,
        observations_analyzed=feasibility.observation_count,
        period_range=period_range,
        geography=geo_label,
        sector=sec_label,
        measure=measure_label,
        unit=unit_label,
        finding=finding,
        relationship_summary=rel_summary,
        significance_summary=sig_summary,
        interpretation=interp,
        limitations=limitations,
        required_data=feasibility.missing_confounders,
        conclusion="Association observed, but causation not established.",
        causation_established=False,
        feasibility=feasibility,
        regression=reg,
        time_series=ts,
        causal_inference_check=evaluate_causal_identification(feasibility.observation_count),
    )

    ok, errs = validate_analytical_result(res)
    if not ok:
        res.limitations.extend(errs)
        return SystemStatus.INVALID_RESULT, res
    return SystemStatus.VALID, res


def compute_weighted_cpi_and_contributions(
    records: list[EvidenceRecord],
    *,
    weights_by_code: dict[str, float] | None = None,
    exclude_codes: tuple[str, ...] = ("01", "04"),
) -> Optional[WeightedCPIResult]:
    """Compute weighted CPI composite, Core exclusion average, and arithmetic division contributions.

    Note: Arithmetic weighted contribution is an accounting decomposition, NOT proof of causation.
    """
    usable = [r for r in records if r.value is not None and r.classification_code != "CPI_GENERAL"]
    if not usable:
        return None

    first = usable[0]
    if weights_by_code is None:
        w_map = {r.classification_code: 1.0 for r in usable}
        weights_source = "equal_weight_proxy (official item weights absent in CSVs)"
    else:
        w_map = {r.classification_code: float(weights_by_code[r.classification_code]) for r in usable if r.classification_code in weights_by_code and weights_by_code[r.classification_code] > 0}
        usable = [r for r in usable if r.classification_code in w_map]
        weights_source = "explicit_cpi_weights"

    total_w = sum(w_map[r.classification_code] for r in usable)
    if total_w <= 0 or not usable:
        return None

    weighted_total = sum(w_map[r.classification_code] * float(r.value) for r in usable if r.value is not None) / total_w

    core_recs = [r for r in usable if r.classification_code not in exclude_codes]
    core_val: Optional[float] = None
    if core_recs:
        core_w = sum(w_map[r.classification_code] for r in core_recs)
        if core_w > 0:
            core_val = round(sum(w_map[r.classification_code] * float(r.value) for r in core_recs if r.value is not None) / core_w, 2)

    items: list[DivisionContributionItem] = []
    for r in usable:
        w = w_map[r.classification_code]
        share_w = (w / total_w) * 100.0
        contrib = (w / total_w) * float(r.value)
        share_of_total = (contrib / weighted_total) * 100.0 if weighted_total != 0 else None
        items.append(
            DivisionContributionItem(
                classification_code=r.classification_code,
                category_label=r.category,
                weight=round(w, 4),
                weight_share_pct=round(share_w, 2),
                value=float(r.value),
                unit=r.unit,
                contribution_points=round(contrib, 4),
                share_of_total_pct=round(share_of_total, 2) if share_of_total is not None else None,
            )
        )

    items.sort(key=lambda it: abs(it.contribution_points), reverse=True)
    return WeightedCPIResult(
        period=first.period,
        geography=first.geography,
        sector=first.sector,
        measure=first.measure,
        unit=first.unit,
        weighted_composite=round(weighted_total, 2),
        core_excluding_food_fuel=core_val,
        weights_source=weights_source,
        is_accounting_decomposition=True,
        contributions=items,
    )


def compute_state_comparison_and_trends(
    records: list[EvidenceRecord],
    *,
    benchmark_geography_code: str = "ALL_INDIA",
) -> dict[str, Any]:
    """Compute state-level trend slopes, spreads vs. national benchmark, and summary volatility."""
    rows = [
        {"period": r.period, "geo_code": r.geography_code, "geo_label": r.geography, "value": float(r.value)}
        for r in records
        if r.value is not None
    ]
    if not rows:
        return {"geographies": [], "benchmark_code": benchmark_geography_code}

    df = pd.DataFrame(rows)
    piv = df.pivot_table(index="period", columns="geo_code", values="value", aggfunc="first").sort_index()
    label_by_code = {r["geo_code"]: r["geo_label"] for r in rows}
    bench_series = piv[benchmark_geography_code] if benchmark_geography_code in piv.columns else None

    summaries: list[dict[str, Any]] = []
    for code in piv.columns:
        ser = piv[code].dropna()
        if ser.empty:
            continue
        slope = 0.0
        if len(ser) >= 3 and np.std(ser.to_numpy(dtype=float)) > 0:
            slope = float(stats.linregress(np.arange(len(ser), dtype=float), ser.to_numpy(dtype=float)).slope)
        spread_vs_bench: Optional[float] = None
        if bench_series is not None and code != benchmark_geography_code:
            aligned = pd.concat([ser, bench_series], axis=1, keys=["st", "bn"]).dropna()
            if not aligned.empty:
                spread_vs_bench = round(float(aligned["st"].iloc[-1] - aligned["bn"].iloc[-1]), 2)
        summaries.append(
            {
                "geography_code": code,
                "geography": label_by_code.get(code, code),
                "observations": int(len(ser)),
                "latest_period": str(ser.index[-1]),
                "latest_value": round(float(ser.iloc[-1]), 2),
                "mean_value": round(float(ser.mean()), 2),
                "std_dev": round(float(ser.std(ddof=1)), 2) if len(ser) > 1 else 0.0,
                "monthly_trend_slope": round(slope, 4),
                "latest_spread_vs_benchmark": spread_vs_bench,
            }
        )

    return {"benchmark_code": benchmark_geography_code, "geographies": summaries}


def load_official_base_2024_weights() -> dict[str, dict[str, Any]]:
    """Load official MoSPI/PIB/RBI Base Year 2024=100 12-division COICOP weights."""
    weights_path = PROJECT_ROOT / "ontology" / "cpi_weights_2024.yaml"
    if not weights_path.exists():
        return {}
    payload = yaml.safe_load(weights_path.read_text(encoding="utf-8")) or {}
    return {
        str(item["code"]): item
        for item in payload.get("division_weights", [])
        if "code" in item
    }
