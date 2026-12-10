"""Evaluation suite: metrics calculation and report generation."""

from __future__ import annotations

from pathlib import Path

from backend.evaluation import evaluate_suite, generate_evaluation_reports


def test_metrics_and_report_generation(eval_runner, tmp_path: Path) -> None:
    """Verify all required evaluation metrics compute cleanly and reports are emitted."""
    suite_eval = evaluate_suite(eval_runner)
    m = suite_eval["metrics"]

    assert m["query_plan_exact_accuracy_pct"] == 100.0
    assert m["field_level_extraction_accuracy_pct"] == 100.0
    assert m["observation_retrieval_accuracy_pct"] == 100.0
    assert m["value_correctness_pct"] == 100.0
    assert m["provenance_correctness_pct"] == 100.0
    assert m["citation_correctness_pct"] == 100.0
    assert m["clarification_accuracy_pct"] == 100.0
    assert m["abstention_correctness_pct"] == 100.0
    assert m["unsupported_answer_rate_pct"] == 0.0
    assert m["latency_ms"]["avg_total_ms"] > 0.0

    report = generate_evaluation_reports(eval_runner, output_dir=tmp_path)
    assert (tmp_path / "evaluation_report.json").exists()
    assert (tmp_path / "evaluation_report.md").exists()
    assert report["test_accounting"]["failed_ground_truth_cases"] == 0
