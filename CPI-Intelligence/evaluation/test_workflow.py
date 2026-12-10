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

    causal_res = eval_runner.run("Why did food inflation rise in October 2026?")
    assert causal_res["status"] == SystemStatus.UNSUPPORTED_REQUEST
    assert [t["node"] for t in causal_res["trace"]] == [
        "question_understanding",
        "answer_generation",
    ]
