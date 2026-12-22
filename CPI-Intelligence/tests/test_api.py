"""Gate 8 API integration tests for all FastAPI v1 endpoints."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.config import PROJECT_ROOT
from backend.data_pipeline import load_to_database
from backend.database import create_engine_from_url, init_db
from backend.main import create_app


@pytest.fixture(scope="module")
def api_client(tmp_path_factory: pytest.TempPathFactory):
    tmp_dir = tmp_path_factory.mktemp("api_db")
    db_url = f"sqlite:///{(tmp_dir / 'api.db').as_posix()}"
    engine = init_db(create_engine_from_url(db_url))
    load_to_database(
        engine=engine,
        raw_dir=PROJECT_ROOT / "data" / "raw" / "cpi",
        processed_dir=tmp_dir / "processed",
    )
    app = create_app(pg_engine=engine, enable_neo4j_on_startup=False)
    with TestClient(app) as client:
        yield client


def test_post_query_valid_clarification_and_no_data(api_client: TestClient) -> None:
    """POST /api/v1/query handles valid lookups, clarification follow-ups, and NO_DATA."""
    # 1. Valid benchmark query
    r1 = api_client.post(
        "/api/v1/query",
        json={"question": "What was India's Combined general CPI inflation rate in October 2026?"},
    )
    assert r1.status_code == 200
    assert "X-Request-ID" in r1.headers
    d1 = r1.json()
    assert d1["status"] == "VALID"
    assert d1["evidence"]["records"][0]["value"] == 6.09
    assert d1["source"]["release_statuses"] == ["provisional"]
    assert "Neo4j" not in d1["answer"]
    assert "PostgreSQL" not in d1["answer"]

    # 2. Clarification required when sector is omitted for All India
    r2 = api_client.post(
        "/api/v1/query",
        json={"question": "What was India's general CPI inflation in October 2026?"},
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["status"] == "NEEDS_CLARIFICATION"
    assert d2["clarification"]["required"] is True
    assert set(d2["clarification"]["options"]) == {"Combined", "Rural", "Urban"}

    # 3. Continue with clarification_context
    r3 = api_client.post(
        "/api/v1/query",
        json={
            "question": "What was India's general CPI inflation in October 2026?",
            "clarification_context": {"sector": "Combined"},
        },
    )
    assert r3.status_code == 200
    assert r3.json()["status"] == "VALID"
    assert r3.json()["evidence"]["records"][0]["value"] == 6.09

    # 4. NO_DATA for December 2026
    r4 = api_client.post(
        "/api/v1/query",
        json={"question": "What was Tamil Nadu Combined general CPI inflation in December 2026?"},
    )
    assert r4.status_code == 200
    assert r4.json()["status"] == "NO_DATA"


def test_explore_trends_and_compare_endpoints(api_client: TestClient) -> None:
    """GET /cpi, /cpi/trends, and /cpi/compare return accurate paginated, trend, and delta data."""
    # 1. Explore CPI paginated
    r_list = api_client.get(
        "/api/v1/cpi",
        params={"geography_code": "TAMIL_NADU", "hierarchy_level": "headline", "page": 1, "page_size": 5},
    )
    assert r_list.status_code == 200
    dl = r_list.json()
    assert dl["total"] == 10
    assert len(dl["items"]) == 5

    # 2. Trends
    r_trend = api_client.get(
        "/api/v1/cpi/trends",
        params={
            "geography_code": "ALL_INDIA",
            "sector_code": "COMBINED",
            "classification_code": "CPI_GENERAL",
            "measure_id": "BOTH",
        },
    )
    assert r_trend.status_code == 200
    dt = r_trend.json()
    assert len(dt["points"]) == 10
    assert dt["period_range"] == ["2026-01", "2026-10"]
    assert dt["points"][-1]["index_value"] == 110.05
    assert dt["points"][-1]["inflation_rate"] == 6.09

    # 3. Period comparison (Sep vs Oct 2026)
    r_cmp = api_client.get(
        "/api/v1/cpi/compare",
        params={
            "compare_by": "period",
            "targets": "2026-09,2026-10",
            "geography_code": "ALL_INDIA",
            "sector_code": "COMBINED",
            "classification_code": "CPI_GENERAL",
            "measure_id": "INFLATION_RATE",
        },
    )
    assert r_cmp.status_code == 200
    dc = r_cmp.json()
    assert dc["partial_comparison"] is False
    assert dc["comparisons"][0]["difference"] == 0.55
    assert dc["comparisons"][0]["difference_unit"] == "percentage_points"

    # 4. Partial geography comparison (Tamil Nadu Rural does not exist)
    r_part = api_client.get(
        "/api/v1/cpi/compare",
        params={
            "compare_by": "geography",
            "targets": "ALL_INDIA,TAMIL_NADU",
            "sector_code": "RURAL",
            "classification_code": "CPI_GENERAL",
            "period_code": "2026-10",
            "measure_id": "INFLATION_RATE",
        },
    )
    assert r_part.status_code == 200
    dp = r_part.json()
    assert dp["partial_comparison"] is True
    assert dp["missing_targets"] == ["TAMIL_NADU"]


def test_metadata_health_and_openapi(api_client: TestClient) -> None:
    """Verify /metadata, /health, and OpenAPI schema."""
    r_meta = api_client.get("/api/v1/metadata")
    assert r_meta.status_code == 200
    dm = r_meta.json()
    assert dm["total_observations"] == 110334
    assert dm["latest_period"] == "2026-11"
    assert len(dm["geographies"]) == 7
    assert len(dm["sectors"]) == 3
    assert len(dm["categories"]) == 532
    assert len(dm["periods"]) == 23
    assert len(dm["datasets"]) == 11

    r_health = api_client.get("/api/v1/health")
    assert r_health.status_code == 200
    dh = r_health.json()
    assert dh["postgres"]["available"] is True
    assert dh["status"] in ("healthy", "degraded")

    r_docs = api_client.get("/openapi.json")
    assert r_docs.status_code == 200
    assert "/api/v1/query" in r_docs.json()["paths"]
