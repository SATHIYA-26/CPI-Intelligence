"""Build and validate the Neo4j CPI knowledge graph from ontology and PostgreSQL."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.config import configure_logging
from backend.database import check_db_connection, create_engine_from_url
from backend.graph import (
    build_knowledge_graph,
    check_neo4j_connection,
    create_neo4j_driver,
    validate_graph_integrity,
)
from backend.ontology_models import load_and_validate_ontology


def main() -> int:
    """CLI entry point to populate and validate Neo4j."""
    configure_logging()
    parser = argparse.ArgumentParser(description="Build and validate the Neo4j CPI knowledge graph.")
    parser.add_argument("--validate-only", action="store_true", help="Skip loading and only validate graph integrity")
    args = parser.parse_args()

    pg_engine = create_engine_from_url()
    pg_ok, pg_status = check_db_connection(pg_engine)
    if not pg_ok:
        print(f"ERROR: PostgreSQL unavailable ({pg_status}).")
        return 1

    driver = create_neo4j_driver()
    neo_ok, neo_status = check_neo4j_connection(driver)
    if not neo_ok:
        print(f"ERROR: Neo4j unavailable ({neo_status}). Run 'docker compose up -d neo4j' and retry.")
        driver.close()
        return 1

    try:
        ontology = load_and_validate_ontology()
        if not args.validate_only:
            counts = build_knowledge_graph(driver, pg_engine, ontology)
            print("Neo4j graph built:", counts)

        report = validate_graph_integrity(driver, pg_engine)
        print("Graph integrity report:", report)
        return 0 if report["valid"] else 1
    finally:
        driver.close()


if __name__ == "__main__":
    sys.exit(main())
