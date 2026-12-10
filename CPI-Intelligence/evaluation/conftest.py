"""Shared pytest fixtures for the Gate 7 evaluation suite."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.config import PROJECT_ROOT
from backend.data_pipeline import load_to_database
from backend.database import check_db_connection, create_engine_from_url, init_db
from backend.graph import check_neo4j_connection, create_neo4j_driver
from backend.workflow import CPIWorkflowRunner


@pytest.fixture(scope="session")
def eval_engine(tmp_path_factory: pytest.TempPathFactory):
    """Return live PostgreSQL engine if reachable, otherwise an isolated populated SQLite DB."""
    live_engine = create_engine_from_url()
    pg_ok, _ = check_db_connection(live_engine)
    if pg_ok:
        return live_engine

    tmp_dir = tmp_path_factory.mktemp("eval_db")
    db_url = f"sqlite:///{(tmp_dir / 'eval.db').as_posix()}"
    engine = init_db(create_engine_from_url(db_url))
    load_to_database(
        engine=engine,
        raw_dir=PROJECT_ROOT / "data" / "raw" / "cpi",
        processed_dir=tmp_dir / "processed",
    )
    return engine


@pytest.fixture(scope="session")
def eval_runner(eval_engine):
    """Return a session-scoped 5-role CPIWorkflowRunner for evaluation tests."""
    neo_ok, _ = check_neo4j_connection()
    driver = create_neo4j_driver() if neo_ok else None
    runner = CPIWorkflowRunner(pg_engine=eval_engine, neo4j_driver=driver, max_retries=1)
    yield runner
    if driver is not None:
        driver.close()
