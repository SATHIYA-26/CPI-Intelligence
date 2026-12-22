"""Layer C shared status enum, typed query requirements, plans, and evidence bundles."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class SystemStatus(str, Enum):
    """Canonical platform response status shared across workflow, API, and tests."""

    VALID = "VALID"
    PARTIAL_DATA = "PARTIAL_DATA"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    NO_DATA = "NO_DATA"
    INVALID_RESULT = "INVALID_RESULT"
    TOOL_ERROR = "TOOL_ERROR"
    UNSUPPORTED_REQUEST = "UNSUPPORTED_REQUEST"


MeasureId = Literal["INDEX_VALUE", "INFLATION_RATE"]
QuestionIntent = Literal[
    "NORMAL_CPI_RETRIEVAL",
    "COMPARISON",
    "TREND_ANALYSIS",
    "REGRESSION_OR_RELATIONSHIP",
    "TIME_SERIES_ANALYSIS",
    "CAUSAL_INFERENCE",
    "FORECASTING",
    "HYBRID_SQL_PLUS_WEB",
    "UNSUPPORTED_ANALYSIS",
]
OperationType = Literal[
    "SINGLE_LOOKUP",
    "HISTORICAL_LOOKUP",
    "PERIOD_COMPARISON",
    "GEOGRAPHY_COMPARISON",
    "SECTOR_COMPARISON",
    "CATEGORY_COMPARISON",
    "TREND_RETRIEVAL",
    "METADATA_LOOKUP",
    "RELATIONSHIP_ANALYSIS",
    "TIME_SERIES_ANALYSIS",
    "CAUSAL_ANALYSIS",
    "FORECAST_CHECK",
    "CATEGORY_ASSOCIATION_SCAN",
    "SECTOR_BEHAVIOR_COMPARISON",
    "THRESHOLD_FILTER",
    "DIVISION_SECTOR_SPREAD",
    "TOP_N_STATES",
    "STATE_VS_NATIONAL",
    "CORE_EXCLUSION",
    "HIERARCHY_COUNT",
    "QUARTERLY_COMPARISON",
    "HYBRID_SQL_WEB",
]
ApprovedFunctionName = Literal[
    "get_cpi_observation",
    "get_cpi_by_geography",
    "get_cpi_by_category",
    "get_cpi_by_sector",
    "get_historical_cpi",
    "compare_cpi_periods",
    "get_cpi_trend",
    "get_available_periods",
    "get_available_categories",
    "get_paired_cpi_series",
    "get_category_panel_series",
    "get_items_by_threshold",
    "get_division_sector_spread",
    "get_top_states",
    "get_states_exceeding_benchmark",
    "get_hierarchy_counts",
    "get_quarterly_and_imputation_summary",
    "get_core_exclusion_inflation",
]


class QuestionRequirements(BaseModel):
    """Structured statistical dimensions extracted from a user's question."""

    raw_question: str = ""
    indicator: str = "CPI"
    geography: Optional[str] = None
    geography_explicit: bool = False
    sector: Optional[str] = None
    sector_explicit: bool = False
    category: Optional[str] = None
    category_explicit: bool = False
    period: Optional[str] = None
    period_explicit: bool = False
    measure: Optional[MeasureId] = None
    measure_explicit: bool = False
    operation: OperationType = "SINGLE_LOOKUP"
    comparison_periods: list[str] = Field(default_factory=list)
    comparison_geographies: list[str] = Field(default_factory=list)
    comparison_sectors: list[str] = Field(default_factory=list)
    comparison_categories: list[str] = Field(default_factory=list)
    start_period: Optional[str] = None
    end_period: Optional[str] = None
    is_causal_question: bool = False
    question_intent: QuestionIntent = "NORMAL_CPI_RETRIEVAL"
    target_category: Optional[str] = None
    explanatory_categories: list[str] = Field(default_factory=list)
    analytical_subtype: Optional[str] = None
    has_unsupported_external_driver: bool = False
    threshold_value: Optional[float] = None
    threshold_op: Optional[Literal["gt", "gte", "lt", "lte"]] = None
    target_hierarchy_level: Optional[str] = None
    top_n: Optional[int] = None
    quarters: list[str] = Field(default_factory=list)
    audit_imputation: bool = False
    classification_codes_filter: list[str] = Field(default_factory=list)
    ambiguous_terms: list[str] = Field(default_factory=list)
    extraction_method: Literal["deterministic", "qwen3_4b", "qwen3_4b_fallback"] = "deterministic"


class QueryPlan(BaseModel):
    """Typed, allow-listed execution plan produced by Query Planning."""

    function_name: Optional[ApprovedFunctionName] = None
    operation: OperationType = "SINGLE_LOOKUP"
    measure_id: Optional[MeasureId] = None
    filters: dict[str, Any] = Field(default_factory=dict)
    requires_clarification: bool = False
    clarification_reason: Optional[str] = None
    clarification_options: list[str] = Field(default_factory=list)
    plan_status: Literal["READY", "NEEDS_CLARIFICATION", "UNSUPPORTED_REQUEST", "INVALID_PLAN"] = "READY"
    rejection_reason: Optional[str] = None


class EvidenceRecord(BaseModel):
    """Single validated CPI statistical observation with full provenance."""

    observation_id: str
    postgres_id: int
    indicator: str = "CPI"
    geography: str
    geography_code: str
    sector: str
    sector_code: str
    category: str
    classification_code: str
    hierarchy_level: str
    period: str
    month_name: str
    year: int
    measure: str
    measure_id: MeasureId
    value: Optional[float] = None
    unit: str
    dataset_code: str
    source_file: str
    source_record_ref: str
    source_release_status: str
    reference_release_status: str
    release_status_display: str
    imputation: Optional[str] = None
    validation_status: str = "VALID"


class ComparisonDelta(BaseModel):
    """Explicit, unit-safe numerical difference between two observations."""

    from_label: str
    to_label: str
    from_value: float
    to_value: float
    difference: float
    difference_unit: str
    percent_change: Optional[float] = None


CausalConclusionType = Literal[
    "Causal effect supported by the analysis.",
    "Association observed, but causation not established.",
    "Insufficient data for a reliable conclusion.",
    "Analysis unsupported.",
]


class FeasibilityCheckResult(BaseModel):
    """Data quality, dependence, sample-size, and causal identification checks prior to analysis."""

    feasible_for_statistics: bool = False
    feasible_for_causation: bool = False
    observation_count: int = 0
    period_coverage: list[str] = Field(default_factory=list)
    missing_periods: list[str] = Field(default_factory=list)
    missing_value_count: int = 0
    duplicate_count: int = 0
    compatible_measures: bool = True
    component_overlap_detected: bool = False
    component_overlap_note: Optional[str] = None
    missing_confounders: list[str] = Field(default_factory=list)
    identification_strategy_available: bool = False
    blocking_reasons: list[str] = Field(default_factory=list)
    required_data_notes: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class RegressionResult(BaseModel):
    """Validated OLS regression and residual diagnostic output."""

    dependent_variable: str
    independent_variables: list[str]
    model_type: Literal["simple_linear", "multiple_linear"]
    n_observations: int
    slope_coefficients: dict[str, float]
    intercept: float
    r_squared: float
    adjusted_r_squared: Optional[float] = None
    pearson_r: Optional[float] = None
    spearman_rho: Optional[float] = None
    p_values: dict[str, float]
    confidence_intervals_95: dict[str, list[float]]
    residual_std_error: Optional[float] = None
    durbin_watson: Optional[float] = None
    shapiro_p_value: Optional[float] = None
    relationship_direction: Literal["positive", "negative", "neutral"]
    relationship_strength: Literal["strong", "moderate", "weak"]
    statistically_significant: bool


class TimeSeriesAnalysisResult(BaseModel):
    """Validated monthly trend, lag cross-correlation, first-difference, and autocorrelation metrics."""

    n_observations: int
    monthly_trend_slopes: dict[str, float] = Field(default_factory=dict)
    lag_correlations: list[dict[str, Any]] = Field(default_factory=list)
    first_diff_correlation: Optional[dict[str, Any]] = None
    stationarity_warning: Optional[str] = None
    autocorrelation_lag1: dict[str, float] = Field(default_factory=dict)
    lead_lag_summary: Optional[str] = None


class CategoryAssociationItem(BaseModel):
    """Single CPI category correlation/regression against headline CPI."""

    classification_code: str
    category_label: str
    hierarchy_level: str
    n_observations: int
    pearson_r: float
    r_squared: float
    p_value: float
    slope: Optional[float] = None


class SectorComparisonAnalysis(BaseModel):
    """Statistical comparison between Rural and Urban inflation series."""

    n_observations: int
    rural_mean: float
    urban_mean: float
    mean_difference_rural_minus_urban: float
    rural_std: float
    urban_std: float
    correlation: float
    correlation_p_value: float
    paired_t_stat: Optional[float] = None
    paired_p_value: Optional[float] = None
    rural_trend_slope: float
    urban_trend_slope: float


EvidenceLevel = Literal[
    "descriptive_trend",
    "statistical_association",
    "weighted_accounting_contribution",
    "external_reported_context",
    "insufficient_for_causation",
]


class DivisionContributionItem(BaseModel):
    """Weighted CPI accounting contribution of an official division or sub-group."""

    classification_code: str
    category_label: str
    weight: float
    weight_share_pct: float
    value: float
    unit: str
    contribution_points: float
    share_of_total_pct: Optional[float] = None


class WeightedCPIResult(BaseModel):
    """Weighted CPI composite and division accounting decomposition."""

    period: str
    geography: str
    sector: str
    measure: str
    unit: str
    weighted_composite: float
    core_excluding_food_fuel: Optional[float] = None
    weights_source: str
    is_accounting_decomposition: bool = True
    contributions: list[DivisionContributionItem] = Field(default_factory=list)


class ExternalWebSource(BaseModel):
    """Validated external policy, RBI, APMC, or regional news evidence record."""

    title: str
    url: str
    domain: str
    credibility_tier: Literal["official_government_rbi", "reputed_financial_press", "unverified"]
    trusted: bool
    extracted_date: Optional[str] = None
    extracted_period: Optional[str] = None
    date_in_scope: bool = True
    snippet: str = ""
    rejection_reason: Optional[str] = None


class HybridWebEvidence(BaseModel):
    """Combined SQL + External Web retrieval provenance and synthesis container."""

    search_queries: list[str] = Field(default_factory=list)
    web_available: bool = True
    web_error: Optional[str] = None
    validated_sources: list[ExternalWebSource] = Field(default_factory=list)
    rejected_source_count: int = 0
    sql_coverage_complete: bool = False
    missing_sql_notes: list[str] = Field(default_factory=list)
    synthesis_summary: str = ""
    causal_disclaimer: str = (
        "External policy/weather reports describe contextual factors reported in sources and do not "
        "by themselves establish econometric causation from CPI observations alone."
    )


class AnalyticalResult(BaseModel):
    """Complete structured output from the statistical and causal feasibility branch."""

    question_intent: QuestionIntent
    method_used: str
    observations_analyzed: int = 0
    period_range: Optional[str] = None
    geography: Optional[str] = None
    sector: Optional[str] = None
    measure: Optional[str] = None
    unit: Optional[str] = None
    finding: str
    relationship_summary: Optional[str] = None
    significance_summary: Optional[str] = None
    interpretation: str
    limitations: list[str] = Field(default_factory=list)
    required_data: list[str] = Field(default_factory=list)
    conclusion: CausalConclusionType
    causation_established: bool = False
    evidence_level: EvidenceLevel = "statistical_association"
    feasibility: FeasibilityCheckResult
    regression: Optional[RegressionResult] = None
    time_series: Optional[TimeSeriesAnalysisResult] = None
    category_rankings: list[CategoryAssociationItem] = Field(default_factory=list)
    sector_behavior: Optional[SectorComparisonAnalysis] = None
    weighted_cpi: Optional[WeightedCPIResult] = None
    causal_inference_check: Optional[dict[str, Any]] = None


class EvidenceBundle(BaseModel):
    """Complete evidence payload returned by Retrieval + Validation."""

    status: SystemStatus
    records: list[EvidenceRecord] = Field(default_factory=list)
    comparisons: list[ComparisonDelta] = Field(default_factory=list)
    missing_targets: list[str] = Field(default_factory=list)
    partial_comparison: bool = False
    validation_events: list[str] = Field(default_factory=list)
    clarification_question: Optional[str] = None
    clarification_options: list[str] = Field(default_factory=list)
    error_message: Optional[str] = None
    warnings: list[str] = Field(default_factory=list)
    retrieval_function: Optional[str] = None
    metadata_result: Optional[dict[str, Any]] = None
    structured_rows: list[dict[str, Any]] = Field(default_factory=list)
    structured_summary_title: Optional[str] = None
    external_sources: list[ExternalWebSource] = Field(default_factory=list)
    hybrid_web: Optional[HybridWebEvidence] = None
    analysis: Optional[AnalyticalResult] = None
