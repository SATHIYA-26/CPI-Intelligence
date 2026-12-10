"""Run Gate 7 evaluation suite and write evaluation_report.json and evaluation_report.md."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.config import configure_logging
from backend.database import check_db_connection, create_engine_from_url
from backend.evaluation import generate_evaluation_reports
from backend.graph import check_neo4j_connection, create_neo4j_driver
from backend.workflow import CPIWorkflowRunner


def main() -> int:
    """Execute evaluation against live PostgreSQL + Neo4j (if available) and emit reports."""
    configure_logging()
    pg_engine = create_engine_from_url()
    pg_ok, pg_status = check_db_connection(pg_engine)
    if not pg_ok:
        print(f"ERROR: PostgreSQL unavailable ({pg_status}).")
        return 1

    neo_ok, _ = check_neo4j_connection()
    driver = create_neo4j_driver() if neo_ok else None
    try:
        runner = CPIWorkflowRunner(pg_engine=pg_engine, neo4j_driver=driver, max_retries=1)
        report = generate_evaluation_reports(runner)
        print("Evaluation completed. Metrics:", report["metrics"])
        return 0 if report["test_accounting"]["failed_ground_truth_cases"] == 0 else 1
    finally:
        if driver is not None:
            driver.close()


if __name__ == "__main__":
    sys.exit(main())
