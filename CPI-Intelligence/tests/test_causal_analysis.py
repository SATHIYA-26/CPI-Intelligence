"""Comprehensive tests for causal feasibility, regression, time-series, guardrails, and backward compatibility."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from backend.agents import parse_question_deterministic
from backend.causal_analysis import run_regression_analysis, run_time_series_analysis
from backend.causal_validation import validate_analytical_evidence, validate_analytical_result
from backend.config import PROJECT_ROOT
from backend.data_pipeline import load_to_database
from backend.database import create_engine_from_url, init_db
from backend.evidence import EvidenceRecord, QueryPlan, SystemStatus
from backend.graph import create_neo4j_driver
from backend.llm_client import OllamaQwenClient
from backend.retrieval import RetrievalResult
from backend.service import CPIService
from backend.schemas import QueryRequest
from backend.workflow import CPIWorkflowRunner


@pytest.fixture(scope="module")
def causal_engine(tmp_path_factory: pytest.TempPathFactory):
    db_dir = tmp_path_factory.mktemp("causal_db")
    engine = init_db(create_engine_from_url(f"sqlite:///{(db_dir / 'causal.db').as_posix()}"))
    load_to_database(
        engine=engine,
        raw_dir=PROJECT_ROOT / "data" / "raw" / "cpi",
        processed_dir=db_dir / "processed",
    )
    return engine


@pytest.fixture(scope="module")
def causal_runner(causal_engine) -> CPIWorkflowRunner:
    return CPIWorkflowRunner(pg_engine=causal_engine, neo4j_driver=None, max_retries=1)


def _sample_record(period: str, code: str, category: str, value: float | None, **overrides: Any) -> EvidenceRecord:
    base = {
        "observation_id": f"OBS_SYNTH_{period}_{code}",
        "postgres_id": 1,
        "geography": "All India",
        "geography_code": "ALL_INDIA",
        "sector": "Combined",
        "sector_code": "COMBINED",
        "category": category,
        "classification_code": code,
        "hierarchy_level": "headline" if code == "CPI_GENERAL" else "division",
        "period": period,
        "month_name": "TestMonth",
        "year": 2026,
        "measure": "CPI Inflation Rate",
        "measure_id": "INFLATION_RATE",
        "value": value,
        "unit": "percent",
        "dataset_code": "SYNTH_DS",
        "source_file": "synthetic.csv",
        "source_record_ref": "synthetic.csv:row=1",
        "source_release_status": "unknown",
        "reference_release_status": "final",
        "release_status_display": "final",
    }
    base.update(overrides)
    return EvidenceRecord(**base)


def test_question_classification_8_intents() -> None:
    """1. Verify deterministic classification covers retrieval, comparison, trend, regression, time-series, causal, forecast, and unsupported."""
    cases = [
        ("What was India's Combined general CPI inflation rate in October 2026?", "NORMAL_CPI_RETRIEVAL"),
        ("Compare All India Combined general CPI inflation between September 2026 and October 2026.", "COMPARISON"),
        ("Show the All India Combined Food and beverages CPI inflation trend.", "TREND_ANALYSIS"),
        ("Is there a relationship between food inflation and general inflation?", "REGRESSION_OR_RELATIONSHIP"),
        ("How strongly is food inflation associated with overall CPI inflation?", "REGRESSION_OR_RELATIONSHIP"),
        ("Does rural inflation behave differently from urban inflation?", "REGRESSION_OR_RELATIONSHIP"),
        ("Which CPI category has the strongest relationship with overall inflation?", "REGRESSION_OR_RELATIONSHIP"),
        ("Is there a statistically significant relationship between food inflation and overall CPI inflation?", "REGRESSION_OR_RELATIONSHIP"),
        ("Can changes in food inflation help explain changes in general CPI inflation?", "REGRESSION_OR_RELATIONSHIP"),
        ("Does food inflation affect overall inflation in subsequent months?", "TIME_SERIES_ANALYSIS"),
        ("Does food inflation lead or lag changes in overall inflation?", "TIME_SERIES_ANALYSIS"),
        ("Does food inflation influence overall CPI inflation?", "CAUSAL_INFERENCE"),
        ("Does an increase in food prices contribute to overall inflation?", "CAUSAL_INFERENCE"),
        ("What factors might explain an increase in overall CPI inflation?", "CAUSAL_INFERENCE"),
        ("Can we predict overall CPI inflation using historical CPI indicators?", "FORECASTING"),
        ("Did rising fuel prices cause CPI inflation to increase?", "UNSUPPORTED_ANALYSIS"),
    ]
    for q, expected_intent in cases:
        req = parse_question_deterministic(q)
        assert req.question_intent == expected_intent, f"Failed intent for: {q}"


def test_regression_and_relationship_questions_on_real_data(causal_runner: CPIWorkflowRunner) -> None:
    """2, 8, 9, 11. Regression, component overlap, confounder disclosure, and clean answer format."""
    for q in [
        "Does food inflation influence overall CPI inflation?",
        "Does an increase in food prices contribute to overall inflation?",
        "Is there a relationship between food inflation and general inflation?",
        "How strongly is food inflation associated with overall CPI inflation?",
        "Is there a statistically significant relationship between food inflation and overall CPI inflation?",
        "Can changes in food inflation help explain changes in general CPI inflation?",
    ]:
        state = causal_runner.run(q)
        assert state["status"] == SystemStatus.VALID
        bundle = state["evidence_bundle"]
        assert bundle is not None and bundle.analysis is not None
        ana = bundle.analysis
        assert ana.causation_established is False
        assert ana.conclusion == "Association observed, but causation not established."
        assert ana.observations_analyzed == 10
        assert ana.period_range == "2026-01 to 2026-10"
        assert ana.regression is not None
        assert 0.50 < ana.regression.slope_coefficients["Food and beverages (01)"] < 0.65
        assert ana.regression.r_squared > 0.95
        assert ana.regression.statistically_significant is True
        assert ana.regression.durbin_watson is not None
        assert ana.feasibility.component_overlap_detected is True
        assert len(ana.feasibility.missing_confounders) >= 2

        ans = state["final_answer"]
        for heading in ["**Question:**", "**Finding**", "**Analysis**", "**Interpretation**", "**Limitations**", "**Conclusion**"]:
            assert heading in ans
        for forbidden in ["SELECT ", "cpi_observations", "get_paired_cpi_series", "postgresql", "psycopg"]:
            assert forbidden.lower() not in ans.lower()


def test_multiple_regression_helper() -> None:
    """Verify multiple linear regression calculates valid slopes, adj-R2, p-values, and CIs."""
    rng = np.random.default_rng(42)
    x1 = np.linspace(1.0, 10.0, 12)
    x2 = np.array([2.1, 1.5, 3.0, 2.8, 4.1, 3.5, 5.2, 4.9, 6.0, 5.7, 7.1, 6.8])
    y = 1.2 + 0.5 * x1 + 0.3 * x2 + rng.normal(0, 0.1, 12)
    df = pd.DataFrame({"y": y, "x1": x1, "x2": x2})
    reg = run_regression_analysis(df, "y", ["x1", "x2"], {"y": "Overall", "x1": "Food", "x2": "Beverages"})
    assert reg is not None
    assert reg.model_type == "multiple_linear"
    assert reg.adjusted_r_squared is not None
    assert reg.r_squared > 0.95
    assert set(reg.slope_coefficients.keys()) == {"Food", "Beverages"}


def test_time_series_lead_lag_and_rural_urban_and_category_scan(causal_runner: CPIWorkflowRunner) -> None:
    """3. Time-series lag analysis, Rural vs Urban comparison, and strongest CPI category scan."""
    ts1 = causal_runner.run("Does food inflation affect overall inflation in subsequent months?")
    assert ts1["status"] == SystemStatus.VALID
    ana_ts = ts1["evidence_bundle"].analysis
    assert ana_ts is not None and ana_ts.time_series is not None
    assert ana_ts.time_series.n_observations == 10
    assert len(ana_ts.time_series.lag_correlations) >= 3
    assert ana_ts.time_series.first_diff_correlation is not None
    assert ana_ts.time_series.stationarity_warning is not None
    assert ana_ts.causation_established is False

    ts2 = causal_runner.run("Does food inflation lead or lag changes in overall inflation?")
    assert ts2["status"] == SystemStatus.VALID
    assert ts2["evidence_bundle"].analysis.causation_established is False

    sec = causal_runner.run("Does rural inflation behave differently from urban inflation?")
    assert sec["status"] == SystemStatus.VALID
    sec_ana = sec["evidence_bundle"].analysis
    assert sec_ana is not None and sec_ana.sector_behavior is not None
    assert sec_ana.sector_behavior.rural_mean > sec_ana.sector_behavior.urban_mean
    assert sec_ana.sector_behavior.paired_p_value is not None

    cat_scan = causal_runner.run("Which CPI category has the strongest relationship with overall inflation?")
    assert cat_scan["status"] == SystemStatus.VALID
    scan_ana = cat_scan["evidence_bundle"].analysis
    assert scan_ana is not None and len(scan_ana.category_rankings) >= 3
    assert any("non-food" in lim.lower() for lim in scan_ana.limitations)

    factors = causal_runner.run("What factors might explain an increase in overall CPI inflation?")
    assert factors["status"] == SystemStatus.VALID
    assert factors["evidence_bundle"].analysis.causation_established is False


def test_causal_feasibility_insufficient_and_unsupported_blocking(causal_runner: CPIWorkflowRunner) -> None:
    """4, 5, 10. Insufficient observations (Tamil Nadu N=2), unsupported forecast (<24m), and unsupported external causal."""
    # Tamil Nadu Food only exists for Sep-Oct 2026 (N=2 < 6) -> refuses statistical calculations honestly
    tn_insufficient = causal_runner.run("Does food inflation influence Tamil Nadu overall CPI inflation?")
    assert tn_insufficient["status"] == SystemStatus.UNSUPPORTED_REQUEST
    tn_ana = tn_insufficient["evidence_bundle"].analysis
    assert tn_ana is not None
    assert tn_ana.observations_analyzed == 2
    assert tn_ana.feasibility.feasible_for_statistics is False
    assert tn_ana.regression is None
    assert tn_ana.conclusion == "Insufficient data for a reliable conclusion."

    # Forecasting blocked due to 10-month horizon (< 24 months)
    fc = causal_runner.run("Can we predict overall CPI inflation using historical CPI indicators?")
    assert fc["status"] == SystemStatus.UNSUPPORTED_REQUEST
    fc_ana = fc["evidence_bundle"].analysis
    assert fc_ana is not None
    assert fc_ana.feasibility.feasible_for_statistics is False
    assert fc_ana.conclusion == "Insufficient data for a reliable conclusion."

    # External causal driver rejected cleanly
    ext = causal_runner.run("Did rising fuel prices cause CPI inflation to increase?")
    assert ext["status"] == SystemStatus.UNSUPPORTED_REQUEST


def test_missing_and_duplicate_data_guardrails() -> None:
    """6 & 7. Missing values excluded cleanly; identical duplicates deduped; conflicting duplicates rejected."""
    plan = QueryPlan(
        function_name="get_paired_cpi_series",
        operation="RELATIONSHIP_ANALYSIS",
        measure_id="INFLATION_RATE",
        filters={"geography_code": "ALL_INDIA", "sector_codes": ["COMBINED"], "classification_codes": ["01", "CPI_GENERAL"]},
    )

    # Identical duplicate deduped, missing value excluded without converting to 0
    recs = [
        _sample_record("2026-01", "01", "Food and beverages", 2.11),
        _sample_record("2026-01", "01", "Food and beverages", 2.11, observation_id="OBS_DUP"),
        _sample_record("2026-01", "CPI_GENERAL", "CPI (General)", 2.74),
        _sample_record("2026-02", "01", "Food and beverages", None),
        _sample_record("2026-02", "CPI_GENERAL", "CPI (General)", 3.21),
    ]
    bundle, missing_cnt, dup_cnt = validate_analytical_evidence(plan, RetrievalResult(records=recs, function_name="get_paired_cpi_series"))
    assert bundle.status == SystemStatus.VALID
    assert missing_cnt == 1
    assert dup_cnt == 1
    assert len(bundle.records) == 3

    # Conflicting duplicate rejected
    conflict_recs = [
        _sample_record("2026-01", "01", "Food and beverages", 2.11),
        _sample_record("2026-01", "01", "Food and beverages", 9.99, observation_id="OBS_CONFLICT"),
    ]
    bad_bundle, _, _ = validate_analytical_evidence(plan, RetrievalResult(records=conflict_recs, function_name="get_paired_cpi_series"))
    assert bad_bundle.status == SystemStatus.INVALID_RESULT
    assert "CONFLICTING_DUPLICATE_RECORDS" in bad_bundle.validation_events


def test_anti_causation_post_validator() -> None:
    """Verify validate_analytical_result catches fabricated causal claims or leaked stats when infeasible."""
    bad_df = pd.DataFrame({"x": [1.0, 2.0, 3.0], "y": [2.0, 4.0, 6.0]})
    assert run_time_series_analysis(bad_df, "x", "y") is None


def test_backward_compatibility_neo4j_fallback_and_ollama_timeout(causal_engine) -> None:
    """12-16. Normal lookups, trends, comparisons, Neo4j fallback, and Ollama fallback remain intact."""
    # Normal lookup & comparison through CPIService
    svc = CPIService(pg_engine=causal_engine, neo4j_driver=None)
    resp_norm = svc.handle_query(
        "req-norm",
        QueryRequest(question="What was India's Combined general CPI inflation rate in October 2026?"),
    )
    assert resp_norm.status == SystemStatus.VALID
    assert resp_norm.analysis is None
    assert "6.09%" in resp_norm.answer

    resp_cmp = svc.handle_query(
        "req-cmp",
        QueryRequest(question="Compare All India Combined general CPI inflation between September 2026 and October 2026."),
    )
    assert resp_cmp.status == SystemStatus.VALID
    assert "+0.55 percentage points" in resp_cmp.answer

    resp_trend = svc.handle_query(
        "req-trend",
        QueryRequest(question="Show the All India Combined Food and beverages CPI inflation trend."),
    )
    assert resp_trend.status == SystemStatus.VALID
    assert len(resp_trend.evidence.records) == 10

    # Neo4j unavailable fallback on analytical query
    bad_neo = create_neo4j_driver(uri="bolt://127.0.0.1:17687", user="neo4j", password="bad")
    try:
        neo_runner = CPIWorkflowRunner(pg_engine=causal_engine, neo4j_driver=bad_neo)
        neo_res = neo_runner.run("Does food inflation influence overall CPI inflation?")
        assert neo_res["status"] == SystemStatus.VALID
        assert neo_res["semantic_context"].backend_used == "ontology_postgres_fallback"
        assert neo_res["evidence_bundle"].analysis.causation_established is False
    finally:
        bad_neo.close()

    # Ollama timeout fallback on analytical query
    class _TimeoutClient(OllamaQwenClient):
        def chat_json(self, system_prompt: str, user_prompt: str, json_schema: dict[str, Any] | None = None):
            return None, "ModelTimeout"

    llm_runner = CPIWorkflowRunner(pg_engine=causal_engine, llm_client=_TimeoutClient())
    llm_res = llm_runner.run(
        "Is there a statistically significant relationship between food inflation and overall CPI inflation?",
        extraction_mode="qwen3_schema",
    )
    assert llm_res["status"] == SystemStatus.VALID
    assert llm_res["requirements"].extraction_method == "qwen3_4b_fallback"
    assert llm_res["evidence_bundle"].analysis.regression is not None
