"""Gate 6 (Layer C) tests: 5-role LangGraph workflow, routing, bounded retries, and Qwen3 fallback."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from backend.config import PROJECT_ROOT
from backend.data_pipeline import load_to_database
from backend.database import check_db_connection, create_engine_from_url, init_db
from backend.evidence import SystemStatus
from backend.graph import check_neo4j_connection, create_neo4j_driver
from backend.llm_client import OllamaQwenClient
from backend.workflow import CPIWorkflowRunner


@pytest.fixture()
def workflow_runner(tmp_path: Path) -> CPIWorkflowRunner:
    db_url = f"sqlite:///{(tmp_path / 'workflow_test.db').as_posix()}"
    engine = init_db(create_engine_from_url(db_url))
    load_to_database(
        engine=engine,
        raw_dir=PROJECT_ROOT / "data" / "raw" / "cpi",
        processed_dir=tmp_path / "processed",
    )
    return CPIWorkflowRunner(pg_engine=engine, neo4j_driver=None, max_retries=1)


def test_workflow_benchmarks_and_period_comparison(workflow_runner: CPIWorkflowRunner) -> None:
    """Complete 5-role workflow answers benchmark queries and comparisons with full citations."""
    # 1. All India Combined General Oct 2026 inflation
    res1 = workflow_runner.run("What was All India Combined general CPI inflation in October 2026?")
    assert res1["status"] == SystemStatus.VALID
    assert "6.09%" in res1["final_answer"]
    assert "provisional" in res1["final_answer"]
    assert "OBS_2024_CURRENT_2026-10_ALL_INDIA_COMBINED_CPI_GENERAL" in res1["final_answer"]
    assert len(res1["trace"]) == 5

    # 2. All India Combined Food and beverages Oct 2026 index
    res2 = workflow_runner.run("What was All India Combined Food and beverages CPI index value in October 2026?")
    assert res2["status"] == SystemStatus.VALID
    assert "112.78" in res2["final_answer"]

    # 3. Period comparison (Sep vs Oct 2026)
    res3 = workflow_runner.run(
        "Compare All India Combined general CPI inflation between September 2026 and October 2026."
    )
    assert res3["status"] == SystemStatus.VALID
    assert "5.54%" in res3["final_answer"]
    assert "6.09%" in res3["final_answer"]
    assert "+0.55 percentage points" in res3["final_answer"]


def test_workflow_clarification_and_followup_continuation(workflow_runner: CPIWorkflowRunner) -> None:
    """Ambiguous sector or category requests clarify first, then succeed when user clarifies."""
    # Missing sector for All India
    clar = workflow_runner.run("What was India's general CPI inflation in October 2026?")
    assert clar["status"] == SystemStatus.NEEDS_CLARIFICATION
    assert set(clar["clarification_options"]) == {"Combined", "Rural", "Urban"}

    # Follow-up with clarification_context resolves cleanly
    resolved = workflow_runner.run(
        "What was India's general CPI inflation in October 2026?",
        clarification_context={"sector": "Combined"},
    )
    assert resolved["status"] == SystemStatus.VALID
    assert "6.09%" in resolved["final_answer"]

    # Ambiguous "food inflation" in Tamil Nadu clarifies 01 vs 01.1, then resolves 01 -> 11.69%
    food_clar = workflow_runner.run("What was Tamil Nadu's food inflation in October 2026?")
    assert food_clar["status"] == SystemStatus.NEEDS_CLARIFICATION
    food_done = workflow_runner.run(
        "What was Tamil Nadu's food inflation in October 2026?",
        clarification_context={"category": "01"},
    )
    assert food_done["status"] == SystemStatus.VALID
    assert "11.69%" in food_done["final_answer"]


def test_workflow_no_data_causal_and_bounded_retry(workflow_runner: CPIWorkflowRunner) -> None:
    """Verify NO_DATA (zero retries), causal short-circuit, and bounded retry on TOOL_ERROR."""
    # Case B: NO_DATA for December 2026
    no_data = workflow_runner.run("What was Tamil Nadu Combined general CPI inflation in December 2026?")
    assert no_data["status"] == SystemStatus.NO_DATA
    assert "December 2026" not in no_data["final_answer"] or "couldn't find" in no_data["final_answer"]
    assert sum(1 for t in no_data["trace"] if t["node"] == "retrieval_and_validation") == 1

    # Case N: Causal question short-circuits straight to answer_generation
    causal = workflow_runner.run("Did rising fuel prices cause CPI inflation to increase?")
    assert causal["status"] == SystemStatus.UNSUPPORTED_REQUEST
    assert "cannot establish economic causation" in causal["final_answer"]
    assert [t["node"] for t in causal["trace"]] == ["question_understanding", "answer_generation"]

    # Case E: Database unavailable triggers bounded retry (1 initial + 1 retry = 2) and TOOL_ERROR
    bad_engine = create_engine_from_url("postgresql+psycopg2://bad:bad@127.0.0.1:59999/none")
    failing_runner = CPIWorkflowRunner(pg_engine=bad_engine, neo4j_driver=None, max_retries=1)
    tool_err = failing_runner.run("What was Tamil Nadu Combined general CPI inflation in October 2026?")
    assert tool_err["status"] == SystemStatus.TOOL_ERROR
    retrieval_calls = [t for t in tool_err["trace"] if t["node"] == "retrieval_and_validation"]
    assert len(retrieval_calls) == 2
    assert "database is unavailable" in tool_err["final_answer"]


def test_qwen3_timeout_fallback_and_schema_validation(tmp_path: Path) -> None:
    """Case M: LLM timeout/invalid JSON must safely fall back to deterministic extraction."""
    db_url = f"sqlite:///{(tmp_path / 'qwen_fallback.db').as_posix()}"
    engine = init_db(create_engine_from_url(db_url))
    load_to_database(
        engine=engine,
        raw_dir=PROJECT_ROOT / "data" / "raw" / "cpi",
        processed_dir=tmp_path / "processed",
    )

    class _TimeoutClient(OllamaQwenClient):
        def chat_json(self, system_prompt: str, user_prompt: str, json_schema: dict[str, Any] | None = None):
            return None, "ModelTimeout"

    runner = CPIWorkflowRunner(pg_engine=engine, llm_client=_TimeoutClient())
    res = runner.run(
        "What was Tamil Nadu Combined general CPI inflation in October 2026?",
        extraction_mode="qwen3_schema",
    )
    assert res["status"] == SystemStatus.VALID
    assert res["requirements"].extraction_method == "qwen3_4b_fallback"
    assert "7.29%" in res["final_answer"]


def test_live_end_to_end_workflow_with_postgres_and_neo4j() -> None:
    """Run complete 5-role workflow against live PostgreSQL 16 and live Neo4j 5."""
    pg_engine = create_engine_from_url()
    pg_ok, _ = check_db_connection(pg_engine)
    neo_ok, _ = check_neo4j_connection()
    if not (pg_ok and neo_ok):
        pytest.skip("Live PostgreSQL/Neo4j not available for Gate 6 integration test.")

    driver = create_neo4j_driver()
    try:
        runner = CPIWorkflowRunner(pg_engine=pg_engine, neo4j_driver=driver, max_retries=1)
        res = runner.run("What was All India Combined general CPI index value in September 2026?")
        assert res["status"] == SystemStatus.VALID
        assert res["semantic_context"].backend_used == "neo4j"
        assert "109.49" in res["final_answer"]
        assert "final" in res["final_answer"]
    finally:
        driver.close()
