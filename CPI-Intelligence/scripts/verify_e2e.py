"""Gate 9 end-to-end readiness check across Layer A, Layer B, Layer C, API, and Frontend."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.database import check_db_connection, create_engine_from_url
from backend.graph import check_neo4j_connection, create_neo4j_driver, validate_graph_integrity
from backend.main import create_app
from backend.ontology_models import load_and_validate_ontology


def main() -> int:
    """Verify all platform layers, live databases, API routes, and build artifacts."""
    pg_engine = create_engine_from_url()
    pg_ok, pg_status = check_db_connection(pg_engine)
    if not pg_ok:
        print(f"FAIL: PostgreSQL unavailable ({pg_status})")
        return 1

    neo_ok, neo_status = check_neo4j_connection()
    if not neo_ok:
        print(f"FAIL: Neo4j unavailable ({neo_status})")
        return 1

    ontology = load_and_validate_ontology()
    driver = create_neo4j_driver()
    try:
        integrity = validate_graph_integrity(driver, pg_engine)
        if not integrity["valid"]:
            print("FAIL: Neo4j integrity check failed:", integrity)
            return 1

        app = create_app(pg_engine=pg_engine, neo4j_driver=driver, enable_neo4j_on_startup=False)
        with TestClient(app) as client:
            health = client.get("/api/v1/health").json()
            assert health["postgres"]["available"] is True
            assert health["neo4j"]["available"] is True

            meta = client.get("/api/v1/metadata").json()
            assert meta["total_observations"] == 7042

            q_valid = client.post(
                "/api/v1/query",
                json={"question": "What was India's Combined general CPI inflation rate in October 2026?"},
            ).json()
            assert q_valid["status"] == "VALID"
            assert q_valid["evidence"]["records"][0]["value"] == 6.09

            q_clar = client.post(
                "/api/v1/query",
                json={"question": "What is the inflation rate in October?"},
            ).json()
            assert q_clar["status"] == "NEEDS_CLARIFICATION"

            q_nodata = client.post(
                "/api/v1/query",
                json={"question": "What was Tamil Nadu Combined general CPI inflation in December 2026?"},
            ).json()
            assert q_nodata["status"] == "NO_DATA"
    finally:
        driver.close()

    eval_report = PROJECT_ROOT / "evaluation" / "evaluation_report.json"
    frontend_dist = PROJECT_ROOT / "frontend" / "dist" / "index.html"
    assert eval_report.exists(), "Missing evaluation_report.json"
    assert frontend_dist.exists(), "Missing frontend/dist/index.html"
    metrics = json.loads(eval_report.read_text(encoding="utf-8"))["metrics"]

    print(
        f"E2E READY: PostgreSQL=OK (7042 obs), Neo4j=OK ({integrity['graph_observation_pointers']} pointers), "
        f"Ontology={ontology.taxonomy.total_classifications} concepts, "
        f"ExactPlanAccuracy={metrics['query_plan_exact_accuracy_pct']}%, FrontendDist=OK"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
