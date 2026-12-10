"""Layer C shared status enum, typed query requirements, plans, and evidence bundles."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class SystemStatus(str, Enum):
    """Canonical platform response status shared across workflow, API, and tests."""

    VALID = "VALID"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    NO_DATA = "NO_DATA"
    INVALID_RESULT = "INVALID_RESULT"
    TOOL_ERROR = "TOOL_ERROR"
    UNSUPPORTED_REQUEST = "UNSUPPORTED_REQUEST"


MeasureId = Literal["INDEX_VALUE", "INFLATION_RATE"]
OperationType = Literal[
    "SINGLE_LOOKUP",
    "HISTORICAL_LOOKUP",
    "PERIOD_COMPARISON",
    "GEOGRAPHY_COMPARISON",
    "SECTOR_COMPARISON",
    "CATEGORY_COMPARISON",
    "TREND_RETRIEVAL",
    "METADATA_LOOKUP",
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
