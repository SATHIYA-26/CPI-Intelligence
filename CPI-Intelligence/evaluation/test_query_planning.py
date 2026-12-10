"""Evaluation suite: Role 3 query-plan exact and field-level accuracy."""

from __future__ import annotations

import json

from backend.evaluation import GROUND_TRUTH_PLANS_PATH, evaluate_suite


def test_role3_query_planning_ground_truth(eval_runner) -> None:
    """Verify exact-plan and field-level accuracy across all 20 ground-truth questions."""
    cases = json.loads(GROUND_TRUTH_PLANS_PATH.read_text(encoding="utf-8"))
    assert len(cases) == 20

    res = evaluate_suite(eval_runner, extraction_mode="deterministic")
    m = res["metrics"]
    assert res["failures"] == [], f"Unexpected failures: {res['failures']}"
    assert m["query_plan_exact_accuracy_pct"] == 100.0
    assert m["field_level_extraction_accuracy_pct"] == 100.0
