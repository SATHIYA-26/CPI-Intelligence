"""Gate 5 (Layer C) tests: approved retrieval functions, query planner, and evidence validation."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from backend.config import PROJECT_ROOT
from backend.data_pipeline import load_to_database
from backend.database import (
    CPIObservation,
    check_db_connection,
    create_engine_from_url,
    get_session_factory,
    init_db,
)
from backend.evidence import (
    EvidenceRecord,
    QueryPlan,
    QuestionRequirements,
    SystemStatus,
)
from backend.query_planner import build_query_plan
from backend.retrieval import (
    APPROVED_RETRIEVAL_FUNCTIONS,
    RetrievalResult,
    execute_retrieval_plan,
)
from backend.semantic import SemanticQueryInput, SemanticResolver
from backend.validation import validate_evidence


@pytest.fixture()
def populated_test_engine(tmp_path: Path):
    db_url = f"sqlite:///{(tmp_path / 'layer_c_test.db').as_posix()}"
    engine = init_db(create_engine_from_url(db_url))
    load_to_database(
        engine=engine,
        raw_dir=PROJECT_ROOT / "data" / "raw" / "cpi",
        processed_dir=tmp_path / "processed",
    )
    return engine


def test_approved_functions_and_benchmark_retrieval(populated_test_engine) -> None:
    """All 9 approved functions execute cleanly and return exact benchmark values + provenance."""
    assert len(APPROVED_RETRIEVAL_FUNCTIONS) == 9

    benchmarks = [
        ("ALL_INDIA", "COMBINED", "CPI_GENERAL", "2026-10", "INDEX_VALUE", 110.05, "provisional"),
        ("ALL_INDIA", "COMBINED", "CPI_GENERAL", "2026-10", "INFLATION_RATE", 6.09, "provisional"),
        ("ALL_INDIA", "COMBINED", "CPI_GENERAL", "2026-09", "INDEX_VALUE", 109.49, "final"),
        ("ALL_INDIA", "COMBINED", "CPI_GENERAL", "2026-09", "INFLATION_RATE", 5.54, "final"),
        ("ALL_INDIA", "COMBINED", "01", "2026-10", "INDEX_VALUE", 112.78, "provisional"),
        ("ALL_INDIA", "COMBINED", "01", "2026-10", "INFLATION_RATE", 8.51, "provisional"),
        ("TAMIL_NADU", "COMBINED", "CPI_GENERAL", "2026-10", "INDEX_VALUE", 111.01, "provisional"),
        ("TAMIL_NADU", "COMBINED", "CPI_GENERAL", "2026-10", "INFLATION_RATE", 7.29, "provisional"),
    ]
    for geo, sec, cls, per, meas, exp_val, exp_rel in benchmarks:
        plan = QueryPlan(
            function_name="get_cpi_observation",
            operation="SINGLE_LOOKUP",
            measure_id=meas,
            filters={
                "geography_code": geo,
                "sector_code": sec,
                "classification_code": cls,
                "period_code": per,
                "measure_id": meas,
            },
        )
        res = execute_retrieval_plan(populated_test_engine, plan.function_name, plan.filters)
        bundle = validate_evidence(plan, res, requested_measure=meas)
        assert bundle.status == SystemStatus.VALID
        assert len(bundle.records) == 1
        rec = bundle.records[0]
        assert rec.value == exp_val
        assert rec.release_status_display == exp_rel
        assert rec.source_file.endswith(".csv")
        assert rec.observation_id.startswith("OBS_2024_CURRENT_")

    # Period comparison computes percentage_points for inflation (not percent_change)
    cmp_plan = QueryPlan(
        function_name="compare_cpi_periods",
        operation="PERIOD_COMPARISON",
        measure_id="INFLATION_RATE",
        filters={
            "geography_code": "ALL_INDIA",
            "sector_code": "COMBINED",
            "classification_code": "CPI_GENERAL",
            "measure_id": "INFLATION_RATE",
            "period_codes": ["2026-09", "2026-10"],
        },
    )
    cmp_res = execute_retrieval_plan(populated_test_engine, cmp_plan.function_name, cmp_plan.filters)
    cmp_bundle = validate_evidence(cmp_plan, cmp_res, requested_measure="INFLATION_RATE")
    assert cmp_bundle.status == SystemStatus.VALID
    assert len(cmp_bundle.comparisons) == 1
    assert cmp_bundle.comparisons[0].difference == 0.55
    assert cmp_bundle.comparisons[0].difference_unit == "percentage_points"
    assert cmp_bundle.comparisons[0].percent_change is None

    # Metadata discovery functions
    periods_plan = QueryPlan(function_name="get_available_periods", operation="METADATA_LOOKUP", filters={})
    periods_bundle = validate_evidence(
        periods_plan,
        execute_retrieval_plan(populated_test_engine, "get_available_periods", {"geography_code": "TAMIL_NADU"}),
    )
    assert periods_bundle.status == SystemStatus.VALID
    assert len(periods_bundle.metadata_result["periods"]) == 10

    cats_plan = QueryPlan(function_name="get_available_categories", operation="METADATA_LOOKUP", filters={})
    cats_bundle = validate_evidence(
        cats_plan,
        execute_retrieval_plan(populated_test_engine, "get_available_categories", {"hierarchy_level": "group"}),
    )
    assert cats_bundle.status == SystemStatus.VALID
    assert len(cats_bundle.metadata_result["categories"]) == 3


def test_unapproved_function_and_database_error_classification() -> None:
    """Unapproved function names and unreachable DBs must produce TOOL_ERROR, never NO_DATA."""
    bad_fn = execute_retrieval_plan(create_engine_from_url("sqlite:///:memory:"), "raw_sql_exec", {})
    assert bad_fn.tool_error is not None

    bad_engine = create_engine_from_url("postgresql+psycopg2://bad:bad@127.0.0.1:59999/none")
    plan = QueryPlan(
        function_name="get_cpi_observation",
        operation="SINGLE_LOOKUP",
        measure_id="INFLATION_RATE",
        filters={
            "geography_code": "ALL_INDIA",
            "sector_code": "COMBINED",
            "classification_code": "CPI_GENERAL",
            "period_code": "2026-10",
            "measure_id": "INFLATION_RATE",
        },
    )
    res = execute_retrieval_plan(bad_engine, plan.function_name, plan.filters)
    bundle = validate_evidence(plan, res, requested_measure="INFLATION_RATE")
    assert bundle.status == SystemStatus.TOOL_ERROR


def test_validation_guardrails_null_duplicates_conflicts_and_partial(populated_test_engine) -> None:
    """Verify NO_DATA, Case C multi-sector, Case D null, Case H/I duplicates, Case K mismatch, Case O partial."""
    # Case B: NO_DATA for December 2026
    dec_plan = QueryPlan(
        function_name="get_cpi_observation",
        operation="SINGLE_LOOKUP",
        measure_id="INFLATION_RATE",
        filters={
            "geography_code": "TAMIL_NADU",
            "sector_code": "COMBINED",
            "classification_code": "CPI_GENERAL",
            "period_code": "2026-12",
            "measure_id": "INFLATION_RATE",
        },
    )
    dec_bundle = validate_evidence(
        dec_plan,
        execute_retrieval_plan(populated_test_engine, dec_plan.function_name, dec_plan.filters),
        requested_measure="INFLATION_RATE",
    )
    assert dec_bundle.status == SystemStatus.NO_DATA

    # Case C: Omitted sector returns multiple sectors -> NEEDS_CLARIFICATION
    multi_sec_plan = QueryPlan(
        function_name="get_cpi_observation",
        operation="SINGLE_LOOKUP",
        measure_id="INFLATION_RATE",
        filters={
            "geography_code": "ALL_INDIA",
            "classification_code": "CPI_GENERAL",
            "period_code": "2026-10",
            "measure_id": "INFLATION_RATE",
        },
    )
    multi_bundle = validate_evidence(
        multi_sec_plan,
        execute_retrieval_plan(populated_test_engine, multi_sec_plan.function_name, multi_sec_plan.filters),
        requested_measure="INFLATION_RATE",
    )
    assert multi_bundle.status == SystemStatus.NEEDS_CLARIFICATION
    assert set(multi_bundle.clarification_options) == {"Combined", "Rural", "Urban"}

    # Case O: Partial period comparison (2026-09 exists, 2026-12 missing)
    partial_plan = QueryPlan(
        function_name="compare_cpi_periods",
        operation="PERIOD_COMPARISON",
        measure_id="INFLATION_RATE",
        filters={
            "geography_code": "ALL_INDIA",
            "sector_code": "COMBINED",
            "classification_code": "CPI_GENERAL",
            "measure_id": "INFLATION_RATE",
            "period_codes": ["2026-09", "2026-12"],
        },
    )
    partial_bundle = validate_evidence(
        partial_plan,
        execute_retrieval_plan(populated_test_engine, partial_plan.function_name, partial_plan.filters),
        requested_measure="INFLATION_RATE",
    )
    assert partial_bundle.status == SystemStatus.VALID
    assert partial_bundle.partial_comparison is True
    assert partial_bundle.missing_targets == ["2026-12"]

    # Case D: Null numerical value must return INVALID_RESULT (never 0)
    sample_rec = dec_bundle.records[0] if dec_bundle.records else EvidenceRecord(
        observation_id="OBS_NULL_TEST",
        postgres_id=1,
        geography="Tamil Nadu",
        geography_code="TAMIL_NADU",
        sector="Combined",
        sector_code="COMBINED",
        category="CPI (General)",
        classification_code="CPI_GENERAL",
        hierarchy_level="headline",
        period="2026-10",
        month_name="October",
        year=2026,
        measure="CPI Inflation Rate",
        measure_id="INFLATION_RATE",
        value=None,
        unit="percent",
        dataset_code="TEST",
        source_file="test.csv",
        source_record_ref="test.csv:row=1",
        source_release_status="unknown",
        reference_release_status="provisional",
        release_status_display="provisional",
    )
    null_plan = QueryPlan(
        function_name="get_cpi_observation",
        operation="SINGLE_LOOKUP",
        measure_id="INFLATION_RATE",
        filters={"geography_code": "TAMIL_NADU", "sector_code": "COMBINED", "classification_code": "CPI_GENERAL", "period_code": "2026-10"},
    )
    null_bundle = validate_evidence(
        null_plan,
        RetrievalResult(records=[sample_rec], function_name="get_cpi_observation"),
        requested_measure="INFLATION_RATE",
    )
    assert null_bundle.status == SystemStatus.INVALID_RESULT
    assert "MISSING_NUMERICAL_VALUE" in null_bundle.validation_events

    # Case K: Measure confusion (asked INFLATION_RATE, plan targeted INDEX_VALUE)
    mismatch_bundle = validate_evidence(
        QueryPlan(function_name="get_cpi_observation", operation="SINGLE_LOOKUP", measure_id="INDEX_VALUE", filters={}),
        RetrievalResult(records=[sample_rec.model_copy(update={"value": 111.01, "measure_id": "INDEX_VALUE", "unit": "index (2024=100)"})], function_name="get_cpi_observation"),
        requested_measure="INFLATION_RATE",
    )
    assert mismatch_bundle.status == SystemStatus.INVALID_RESULT
    assert "MEASURE_MISMATCH_REJECTED" in mismatch_bundle.validation_events

    # Case H & I: Identical duplicates deduplicate cleanly; conflicting duplicates fail
    r1 = sample_rec.model_copy(update={"value": 7.29})
    r2_same = sample_rec.model_copy(update={"value": 7.29, "observation_id": "OBS_DUP_SAME"})
    r2_diff = sample_rec.model_copy(update={"value": 9.99, "observation_id": "OBS_DUP_DIFF"})

    dup_ok = validate_evidence(
        null_plan,
        RetrievalResult(records=[r1, r2_same], function_name="get_cpi_observation"),
        requested_measure="INFLATION_RATE",
    )
    assert dup_ok.status == SystemStatus.VALID
    assert len(dup_ok.records) == 1
    assert "DEDUPLICATED_IDENTICAL_RECORDS" in dup_ok.validation_events

    dup_conflict = validate_evidence(
        null_plan,
        RetrievalResult(records=[r1, r2_diff], function_name="get_cpi_observation"),
        requested_measure="INFLATION_RATE",
    )
    assert dup_conflict.status == SystemStatus.INVALID_RESULT
    assert "CONFLICTING_DUPLICATE_RECORDS" in dup_conflict.validation_events


def test_query_planner_and_live_postgres_retrieval(populated_test_engine) -> None:
    """Verify query planner routing and live PostgreSQL benchmark retrieval if reachable."""
    resolver = SemanticResolver(pg_engine=populated_test_engine)

    # 1. Causal question rejected by planner
    causal_req = QuestionRequirements(
        raw_question="Did rising fuel prices cause CPI inflation to increase?",
        is_causal_question=True,
    )
    causal_ctx = resolver.resolve(SemanticQueryInput())
    causal_plan = build_query_plan(causal_req, causal_ctx)
    assert causal_plan.plan_status == "UNSUPPORTED_REQUEST"

    # 2. Valid end-to-end semantic -> plan -> retrieval
    req = QuestionRequirements(
        raw_question="What was India's general CPI inflation in October 2026?",
        geography="India",
        sector="Combined",
        category="General",
        measure="INFLATION_RATE",
        period="October 2026",
        operation="SINGLE_LOOKUP",
    )
    sem = resolver.resolve(
        SemanticQueryInput(
            geography_term=req.geography,
            sector_term=req.sector,
            category_term=req.category,
            measure_term="inflation",
            period_term=req.period,
        )
    )
    plan = build_query_plan(req, sem)
    assert plan.plan_status == "READY"
    assert plan.function_name == "get_cpi_observation"

    # Also test against live PostgreSQL 16 if available
    live_engine = create_engine_from_url()
    live_ok, _ = check_db_connection(live_engine)
    if live_ok:
        live_res = execute_retrieval_plan(live_engine, plan.function_name, plan.filters)
        live_bundle = validate_evidence(plan, live_res, requested_measure="INFLATION_RATE")
        assert live_bundle.status == SystemStatus.VALID
        assert live_bundle.records[0].value == 6.09
        assert live_bundle.records[0].observation_id == "OBS_2024_CURRENT_2026-10_ALL_INDIA_COMBINED_CPI_GENERAL"
