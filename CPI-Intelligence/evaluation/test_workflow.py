"""Evaluation suite: LangGraph workflow routing, observability traces, and abstention."""

from __future__ import annotations

from backend.evidence import SystemStatus


def test_workflow_traces_and_routing(eval_runner) -> None:
    """Verify full 5-node execution trace for valid lookup and short-circuiting for causal queries."""
    valid_res = eval_runner.run("What was All India Combined general CPI index value in September 2026?")
    assert valid_res["status"] == SystemStatus.VALID
    assert [t["node"] for t in valid_res["trace"]] == [
        "question_understanding",
        "semantic_reasoning",
        "query_planning",
        "retrieval_and_validation",
        "answer_generation",
    ]
    assert all(isinstance(t["duration_ms"], float) for t in valid_res["trace"])

    # External-driver causal query short-circuits cleanly as unsupported
    ext_causal = eval_runner.run("Did rising fuel prices cause CPI inflation to increase?")
    assert ext_causal["status"] == SystemStatus.UNSUPPORTED_REQUEST
    assert [t["node"] for t in ext_causal["trace"]] == [
        "question_understanding",
        "answer_generation",
    ]

    # Internal single-period why question enters causal feasibility branch and rejects causal attribution honestly
    why_res = eval_runner.run("Why did food inflation rise in October 2026?")
    assert why_res["status"] == SystemStatus.UNSUPPORTED_REQUEST
    assert [t["node"] for t in why_res["trace"]] == [
        "question_understanding",
        "semantic_reasoning",
        "query_planning",
        "analytical_retrieval_and_prep",
        "statistical_and_causal_analysis",
        "answer_generation",
    ]
    why_analysis = why_res["evidence_bundle"].analysis
    assert why_analysis is not None
    assert why_analysis.causation_established is False
    assert why_analysis.conclusion == "Analysis unsupported."

    # Relationship / causal feasibility query over CPI series examines association without claiming causation
    rel_res = eval_runner.run("Does food inflation influence overall CPI inflation?")
    assert rel_res["status"] == SystemStatus.VALID
    assert [t["node"] for t in rel_res["trace"]] == [
        "question_understanding",
        "semantic_reasoning",
        "query_planning",
        "analytical_retrieval_and_prep",
        "statistical_and_causal_analysis",
        "answer_generation",
    ]
    rel_analysis = rel_res["evidence_bundle"].analysis
    assert rel_analysis is not None
    assert rel_analysis.causation_established is False
    assert rel_analysis.conclusion == "Association observed, but causation not established."
    assert rel_analysis.feasibility.component_overlap_detected is True
