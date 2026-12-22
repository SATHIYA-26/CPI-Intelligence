"""Pydantic request and response schemas for FastAPI v1 endpoints."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from backend.agents import ExtractionMode
from backend.evidence import (
    AnalyticalResult,
    ComparisonDelta,
    EvidenceRecord,
    ExternalWebSource,
    HybridWebEvidence,
    SystemStatus,
)


class QueryRequest(BaseModel):
    """Natural-language CPI query request payload."""

    question: str = Field(..., min_length=2, max_length=500)
    clarification_context: Optional[dict[str, Any]] = None
    extraction_mode: ExtractionMode = "deterministic"


class InterpretationSummary(BaseModel):
    """User-friendly interpretation of extracted statistical dimensions."""

    indicator: str = "Consumer Price Index (CPI)"
    geography: Optional[str] = None
    sector: Optional[str] = None
    category: Optional[str] = None
    classification_code: Optional[str] = None
    period: Optional[str] = None
    measure: Optional[str] = None
    unit: Optional[str] = None
    operation: str = "SINGLE_LOOKUP"
    question_intent: Optional[str] = None


class ClarificationPayload(BaseModel):
    """Clarification prompt and selectable choices when input is ambiguous."""

    required: bool = False
    question: Optional[str] = None
    options: list[str] = Field(default_factory=list)
    preserved_context: dict[str, Any] = Field(default_factory=dict)


class SourceSummary(BaseModel):
    """Human-readable provenance and release metadata."""

    publisher: str = "MoSPI eSankhyiki"
    base_year: int = 2024
    source_files: list[str] = Field(default_factory=list)
    release_statuses: list[str] = Field(default_factory=list)
    observation_ids: list[str] = Field(default_factory=list)


class EvidencePayload(BaseModel):
    """Validated statistical evidence returned by the retrieval engine."""

    records: list[EvidenceRecord] = Field(default_factory=list)
    comparisons: list[ComparisonDelta] = Field(default_factory=list)
    missing_targets: list[str] = Field(default_factory=list)
    partial_comparison: bool = False
    warnings: list[str] = Field(default_factory=list)
    structured_rows: list[dict[str, Any]] = Field(default_factory=list)
    structured_summary_title: Optional[str] = None
    external_sources: list[ExternalWebSource] = Field(default_factory=list)
    hybrid_web: Optional[HybridWebEvidence] = None


class QueryResponse(BaseModel):
    """Structured API response for POST /api/v1/query."""

    request_id: str
    status: SystemStatus
    answer: str
    interpretation: InterpretationSummary
    evidence: EvidencePayload
    source: SourceSummary
    clarification: ClarificationPayload
    analysis: Optional[AnalyticalResult] = None
    error: Optional[str] = None


class ObservationListItem(BaseModel):
    """Single row in Explore Data / paginated CPI table."""

    observation_id: str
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
    index_value: Optional[float] = None
    inflation_rate: Optional[float] = None
    release_status: str
    source_file: str


class PaginatedCPIResponse(BaseModel):
    """Paginated response for GET /api/v1/cpi."""

    request_id: str
    total: int
    page: int
    page_size: int
    total_pages: int
    items: list[ObservationListItem]


class TrendPoint(BaseModel):
    """Single chronological observation point for Trends charts."""

    period: str
    month_name: str
    year: int
    index_value: Optional[float] = None
    inflation_rate: Optional[float] = None
    release_status: str
    source_file: str
    observation_id: str


class TrendsResponse(BaseModel):
    """Response for GET /api/v1/cpi/trends."""

    request_id: str
    geography: str
    geography_code: str
    sector: str
    sector_code: str
    category: str
    classification_code: str
    measure_id: Literal["INDEX_VALUE", "INFLATION_RATE", "BOTH"]
    unit: str
    period_range: list[str]
    source_files: list[str]
    points: list[TrendPoint]


class CompareResponse(BaseModel):
    """Response for GET /api/v1/cpi/compare."""

    request_id: str
    compare_by: Literal["period", "geography", "sector", "category"]
    measure_id: Literal["INDEX_VALUE", "INFLATION_RATE"]
    measure_label: str
    unit: str
    records: list[EvidenceRecord]
    comparisons: list[ComparisonDelta]
    missing_targets: list[str]
    partial_comparison: bool
    source_files: list[str]


class MetadataResponse(BaseModel):
    """Available dimensions, coverage summary, and datasets from the live database."""

    request_id: str
    base_year: int
    total_observations: int
    latest_period: Optional[str]
    period_range: list[str]
    geographies: list[dict[str, Any]]
    sectors: list[dict[str, Any]]
    categories: list[dict[str, Any]]
    measures: list[dict[str, Any]]
    periods: list[dict[str, Any]]
    datasets: list[dict[str, Any]]


class HealthResponse(BaseModel):
    """Structured service health report."""

    request_id: str
    status: Literal["healthy", "degraded", "unhealthy"]
    backend: str
    postgres: dict[str, Any]
    neo4j: dict[str, Any]
    llm: dict[str, Any]
