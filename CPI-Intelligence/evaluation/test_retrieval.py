"""Evaluation suite: Role 4 observation retrieval, value, provenance, and citation accuracy."""

from __future__ import annotations

import json

from backend.evaluation import GROUND_TRUTH_OBS_PATH, evaluate_suite


def test_role4_observation_ground_truth(eval_runner) -> None:
    """Verify 100% value, provenance, and citation accuracy on verified source observations."""
    obs_cases = json.loads(GROUND_TRUTH_OBS_PATH.read_text(encoding="utf-8"))
    assert len(obs_cases) == 10

    res = evaluate_suite(eval_runner, extraction_mode="deterministic")
    m = res["metrics"]
    assert m["observation_retrieval_accuracy_pct"] == 100.0
    assert m["value_correctness_pct"] == 100.0
    assert m["provenance_correctness_pct"] == 100.0
    assert m["citation_correctness_pct"] == 100.0
