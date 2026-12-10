"""Evaluation suite: clarification accuracy on ambiguous vs well-specified questions."""

from __future__ import annotations

from backend.evidence import SystemStatus


def test_clarification_triggers_and_avoidance(eval_runner) -> None:
    """System must clarify ambiguous inputs and avoid unnecessary clarification on complete inputs."""
    # Must clarify
    ambiguous_questions = [
        "What is the inflation rate in October?",
        "What was All India general CPI inflation in October 2026?",
        "What was Tamil Nadu's food inflation in October 2026?",
        "What was Tamil Nadu Combined general CPI value in October 2026?",
        "What was All India Combined Eggs inflation in October 2026?",
    ]
    for q in ambiguous_questions:
        res = eval_runner.run(q)
        assert res["status"] == SystemStatus.NEEDS_CLARIFICATION, f"Expected clarification for: {q}"
        assert res.get("clarification_question")

    # Must NOT ask unnecessary clarification
    clear_questions = [
        "What was India's Combined general CPI inflation rate in October 2026?",
        "What was Tamil Nadu Combined general CPI inflation in October 2026?",
        "What was All India Combined Food and beverages CPI index value in October 2026?",
    ]
    for q in clear_questions:
        res = eval_runner.run(q)
        assert res["status"] == SystemStatus.VALID, f"Unexpected clarification for: {q}"
