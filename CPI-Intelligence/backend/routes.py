"""FastAPI v1 route definitions with typed validation and safe error mapping."""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from backend.schemas import (
    CompareResponse,
    HealthResponse,
    MetadataResponse,
    PaginatedCPIResponse,
    QueryRequest,
    QueryResponse,
    TrendsResponse,
)
from backend.service import CPIService

router = APIRouter(prefix="/api/v1", tags=["CPI Intelligence v1"])


def get_service(request: Request) -> CPIService:
    """Resolve CPIService from FastAPI application state."""
    return request.app.state.cpi_service


def get_request_id(request: Request) -> str:
    """Return per-request correlation ID attached by middleware."""
    return getattr(request.state, "request_id", "unknown")


@router.post("/query", response_model=QueryResponse, summary="Ask a natural-language CPI question")
def post_query(
    payload: QueryRequest,
    request: Request,
    service: CPIService = Depends(get_service),
) -> QueryResponse:
    """Interpret, semantically resolve, retrieve, validate, and answer a CPI question."""
    return service.handle_query(get_request_id(request), payload)


@router.get("/cpi", response_model=PaginatedCPIResponse, summary="Explore CPI observations")
def get_cpi_observations(
    request: Request,
    geography_code: Optional[str] = Query(default=None),
    sector_code: Optional[str] = Query(default=None),
    classification_code: Optional[str] = Query(default=None),
    hierarchy_level: Optional[str] = Query(default=None),
    period_code: Optional[str] = Query(default=None),
    start_period: Optional[str] = Query(default=None),
    end_period: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    sort_by: Literal["period", "geography", "sector", "category", "index_value", "inflation_rate"] = Query(default="period"),
    sort_order: Literal["asc", "desc"] = Query(default="desc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    service: CPIService = Depends(get_service),
) -> PaginatedCPIResponse:
    """Filter, sort, and paginate validated CPI observations."""
    return service.explore_observations(
        get_request_id(request),
        geography_code=geography_code,
        sector_code=sector_code,
        classification_code=classification_code,
        hierarchy_level=hierarchy_level,
        period_code=period_code,
        start_period=start_period,
        end_period=end_period,
        search=search,
        sort_by=sort_by,
        sort_order=sort_order,
        page=page,
        page_size=page_size,
    )


@router.get("/cpi/trends", response_model=TrendsResponse, summary="Retrieve chronological CPI trends")
def get_cpi_trends(
    request: Request,
    geography_code: str = Query(default="ALL_INDIA"),
    sector_code: str = Query(default="COMBINED"),
    classification_code: str = Query(default="CPI_GENERAL"),
    measure_id: Literal["INDEX_VALUE", "INFLATION_RATE", "BOTH"] = Query(default="INFLATION_RATE"),
    start_period: Optional[str] = Query(default=None),
    end_period: Optional[str] = Query(default=None),
    service: CPIService = Depends(get_service),
) -> TrendsResponse:
    """Return chronological trend data with explicit units and source citations."""
    return service.get_trends(
        get_request_id(request),
        geography_code=geography_code,
        sector_code=sector_code,
        classification_code=classification_code,
        measure_id=measure_id,
        start_period=start_period,
        end_period=end_period,
    )


@router.get("/cpi/compare", response_model=CompareResponse, summary="Compare CPI across dimensions or periods")
def get_cpi_compare(
    request: Request,
    compare_by: Literal["period", "geography", "sector", "category"] = Query(...),
    targets: str = Query(..., description="Comma-separated codes/periods to compare"),
    geography_code: str = Query(default="ALL_INDIA"),
    sector_code: str = Query(default="COMBINED"),
    classification_code: str = Query(default="CPI_GENERAL"),
    period_code: str = Query(default="2026-10"),
    measure_id: Literal["INDEX_VALUE", "INFLATION_RATE"] = Query(default="INFLATION_RATE"),
    service: CPIService = Depends(get_service),
) -> CompareResponse:
    """Compare CPI observations across selected targets and compute unit-safe deltas."""
    target_list = [t.strip() for t in targets.split(",") if t.strip()]
    if len(target_list) < 2:
        raise HTTPException(status_code=422, detail="Provide at least two comma-separated targets to compare.")
    return service.compare(
        get_request_id(request),
        compare_by=compare_by,
        targets=target_list,
        geography_code=geography_code,
        sector_code=sector_code,
        classification_code=classification_code,
        period_code=period_code,
        measure_id=measure_id,
    )


@router.get("/metadata", response_model=MetadataResponse, summary="List available CPI dimensions and datasets")
def get_metadata(
    request: Request,
    service: CPIService = Depends(get_service),
) -> MetadataResponse:
    """Return available geographies, sectors, categories, measures, periods, and source datasets."""
    return service.get_metadata(get_request_id(request))


@router.get("/health", response_model=HealthResponse, summary="Check backend, database, graph, and model health")
def get_health(
    request: Request,
    service: CPIService = Depends(get_service),
) -> HealthResponse:
    """Check service availability, distinguishing primary PostgreSQL health from optional Neo4j/Ollama."""
    return service.get_health(get_request_id(request))
