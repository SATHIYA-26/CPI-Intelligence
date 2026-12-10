"""Evaluation suite: all 16 required trust guardrails (Cases A through P)."""

from __future__ import annotations

from typing import Any

from backend.database import create_engine_from_url
from backend.evidence import EvidenceRecord, QueryPlan, SystemStatus
from backend.graph import create_neo4j_driver
from backend.llm_client import OllamaQwenClient
from backend.retrieval import RetrievalResult
from backend.semantic import SemanticQueryInput, SemanticResolver
from backend.validation import validate_evidence
from backend.workflow import CPIWorkflowRunner


def _sample_record(**overrides: Any) -> EvidenceRecord:
    base = {
        "observation_id": "OBS_TEST_001",
        "postgres_id": 1,
        "geography": "Tamil Nadu",
        "geography_code": "TAMIL_NADU",
        "sector": "Combined",
        "sector_code": "COMBINED",
        "category": "CPI (General)",
        "classification_code": "CPI_GENERAL",
        "hierarchy_level": "headline",
        "period": "2026-10",
        "month_name": "October",
        "year": 2026,
        "measure": "CPI Inflation Rate",
        "measure_id": "INFLATION_RATE",
        "value": 7.29,
        "unit": "percent",
        "dataset_code": "TEST_DS",
        "source_file": "tamil_nadu_combined_general_2026_jan_oct.csv",
        "source_record_ref": "tamil_nadu_combined_general_2026_jan_oct.csv:row=1",
        "source_release_status": "unknown",
        "reference_release_status": "provisional",
        "release_status_display": "provisional",
    }
    base.update(overrides)
    return EvidenceRecord(**base)


def test_guardrails_cases_a_through_p(eval_runner, eval_engine) -> None:
    """Verify every required evaluation case (A–P) from Part 14.5."""
    # Case A — Ambiguous question
    case_a = eval_runner.run("What is the inflation rate in October?")
    assert case_a["status"] == SystemStatus.NEEDS_CLARIFICATION

    # Case B — No matching data (not a DB failure)
    case_b = eval_runner.run("What was Tamil Nadu Combined CPI inflation in December 2026?")
    assert case_b["status"] == SystemStatus.NO_DATA
    assert "couldn't find" in case_b["final_answer"].lower()

    # Case C — Multiple matching sectors without sector specified
    case_c = eval_runner.run("What is the CPI inflation rate in All India in October 2026?")
    assert case_c["status"] == SystemStatus.NEEDS_CLARIFICATION
    assert set(case_c["clarification_options"]) == {"Combined", "Rural", "Urban"}

    # Case D — Missing numerical value (must NOT return 0)
    plan_d = QueryPlan(
        function_name="get_cpi_observation",
        operation="SINGLE_LOOKUP",
        measure_id="INFLATION_RATE",
        filters={
            "geography_code": "TAMIL_NADU",
            "sector_code": "COMBINED",
            "classification_code": "CPI_GENERAL",
            "period_code": "2026-10",
        },
    )
    case_d = validate_evidence(
        plan_d,
        RetrievalResult(records=[_sample_record(value=None)], function_name="get_cpi_observation"),
        requested_measure="INFLATION_RATE",
    )
    assert case_d.status == SystemStatus.INVALID_RESULT
    assert "MISSING_NUMERICAL_VALUE" in case_d.validation_events

    # Case E — Database failure (must return TOOL_ERROR, never NO_DATA)
    bad_pg = create_engine_from_url("postgresql+psycopg2://bad:bad@127.0.0.1:59999/none")
    case_e = CPIWorkflowRunner(pg_engine=bad_pg, max_retries=1).run(
        "What was Tamil Nadu Combined general CPI inflation in October 2026?"
    )
    assert case_e["status"] == SystemStatus.TOOL_ERROR

    # Case F — Neo4j failure (safe fallback, discloses limitation)
    bad_neo = create_neo4j_driver(uri="bolt://127.0.0.1:17687", user="neo4j", password="bad")
    try:
        case_f = CPIWorkflowRunner(pg_engine=eval_engine, neo4j_driver=bad_neo).run(
            "What was Tamil Nadu Combined general CPI inflation in October 2026?"
        )
        assert case_f["status"] == SystemStatus.VALID
        assert case_f["semantic_context"].backend_used == "ontology_postgres_fallback"
        assert "fallback" in case_f["final_answer"].lower()
    finally:
        bad_neo.close()

    # Case G — Invalid / unmapped category
    case_g = eval_runner.run("What was All India Combined fuel inflation in October 2026?")
    assert case_g["status"] == SystemStatus.UNSUPPORTED_REQUEST

    # Case H — Identical duplicate records deduplicated safely
    r1 = _sample_record(value=7.29)
    r2_same = _sample_record(value=7.29, observation_id="OBS_TEST_002")
    case_h = validate_evidence(
        plan_d,
        RetrievalResult(records=[r1, r2_same], function_name="get_cpi_observation"),
        requested_measure="INFLATION_RATE",
    )
    assert case_h.status == SystemStatus.VALID
    assert len(case_h.records) == 1
    assert "DEDUPLICATED_IDENTICAL_RECORDS" in case_h.validation_events

    # Case I — Conflicting duplicate records rejected
    r2_diff = _sample_record(value=8.10, observation_id="OBS_TEST_003")
    case_i = validate_evidence(
        plan_d,
        RetrievalResult(records=[r1, r2_diff], function_name="get_cpi_observation"),
        requested_measure="INFLATION_RATE",
    )
    assert case_i.status == SystemStatus.INVALID_RESULT
    assert "CONFLICTING_DUPLICATE_RECORDS" in case_i.validation_events

    # Case J — Invalid period rejected before query execution
    case_j = eval_runner.run("What was All India Combined general CPI inflation in 2026-13?")
    assert case_j["status"] == SystemStatus.UNSUPPORTED_REQUEST
    assert not any(t["node"] == "retrieval_and_validation" for t in case_j["trace"])

    # Case K — Index vs Inflation confusion rejected
    plan_k = QueryPlan(
        function_name="get_cpi_observation",
        operation="SINGLE_LOOKUP",
        measure_id="INDEX_VALUE",
        filters=plan_d.filters,
    )
    case_k = validate_evidence(
        plan_k,
        RetrievalResult(
            records=[_sample_record(value=111.01, measure_id="INDEX_VALUE", unit="index (2024=100)")],
            function_name="get_cpi_observation",
        ),
        requested_measure="INFLATION_RATE",
    )
    assert case_k.status == SystemStatus.INVALID_RESULT
    assert "MEASURE_MISMATCH_REJECTED" in case_k.validation_events

    # Case L — Provisional observation preserves provisional label
    case_l = eval_runner.run("What was India's Combined general CPI inflation rate in October 2026?")
    assert case_l["status"] == SystemStatus.VALID
    assert "provisional" in case_l["final_answer"].lower()

    # Case M — Model timeout falls back deterministically without fabricating
    class _TimeoutClient(OllamaQwenClient):
        def chat_json(self, system_prompt: str, user_prompt: str, json_schema: dict[str, Any] | None = None):
            return None, "ModelTimeout"

    case_m = CPIWorkflowRunner(pg_engine=eval_engine, llm_client=_TimeoutClient()).run(
        "What was Tamil Nadu Combined general CPI inflation in October 2026?",
        extraction_mode="qwen3_schema",
    )
    assert case_m["status"] == SystemStatus.VALID
    assert "7.29%" in case_m["final_answer"]

    # Case N — Causal question rejected cleanly
    case_n = eval_runner.run("Did rising fuel prices cause CPI inflation to increase?")
    assert case_n["status"] == SystemStatus.UNSUPPORTED_REQUEST
    assert "causation" in case_n["final_answer"].lower()

    # Case O — Partial comparison reports available record and missing target
    case_o = eval_runner.run(
        "Compare All India Combined general CPI inflation between September 2026 and December 2026."
    )
    assert case_o["status"] == SystemStatus.VALID
    assert case_o["evidence_bundle"].partial_comparison is True
    assert case_o["evidence_bundle"].missing_targets == ["2026-12"]
    assert "5.54%" in case_o["final_answer"]
    assert "2026-12" in case_o["final_answer"]

    # Case P — Partial semantic resolution (category resolves, geography missing) clarifies geography
    case_p_missing_geo = eval_runner.run("What was Food and beverages inflation in October 2026?")
    assert case_p_missing_geo["status"] == SystemStatus.NEEDS_CLARIFICATION
    assert "geography" in case_p_missing_geo["final_answer"].lower()
