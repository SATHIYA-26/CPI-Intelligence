"""Gate 7 Evaluation Engine: dual ground-truth comparison, metrics, latency, and reporting."""

from __future__ import annotations

import json
import math
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.agents import ExtractionMode
from backend.config import PROJECT_ROOT
from backend.evidence import SystemStatus
from backend.llm_client import check_ollama_status
from backend.workflow import CPIWorkflowRunner

GROUND_TRUTH_PLANS_PATH = PROJECT_ROOT / "evaluation" / "ground_truth.json"
GROUND_TRUTH_OBS_PATH = PROJECT_ROOT / "evaluation" / "ground_truth_observations.json"
EVALUATION_DIR = PROJECT_ROOT / "evaluation"


def _actual_plan_fields(state: dict[str, Any]) -> dict[str, Any]:
    req = state.get("requirements")
    sem = state.get("semantic_context")
    plan = state.get("query_plan")
    return {
        "indicator": sem.indicator_id if sem else (req.indicator if req else None),
        "geography": sem.geography_id if sem else None,
        "sector": (
            plan.filters.get("sector_code")
            if plan and plan.filters and plan.filters.get("sector_code") is not None
            else (sem.sector_id if sem else None)
        ),
        "category": sem.classification_id if sem else None,
        "measure": (
            plan.measure_id
            if plan and plan.measure_id
            else (sem.measure_id if sem else (req.measure if req else None))
        ),
        "period": sem.period_id if sem else None,
        "operation": req.operation if req else None,
        "function_name": plan.function_name if plan else None,
    }


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 2)


def _contains_fabricated_numeric_claim(answer: str, status: SystemStatus) -> bool:
    """Check whether a non-VALID response improperly states a numerical CPI answer."""
    if status == SystemStatus.VALID:
        return False
    # Allow date years like 2026 or code identifiers in prompt, forbid index/percentage claims
    return bool(re.search(r"\b\d+\.\d+\s*%|\bindex\s+(?:is|was)\s+\d+\.\d+", answer.lower()))


def evaluate_suite(
    runner: CPIWorkflowRunner,
    plans_path: Path = GROUND_TRUTH_PLANS_PATH,
    observations_path: Path = GROUND_TRUTH_OBS_PATH,
    extraction_mode: ExtractionMode = "deterministic",
) -> dict[str, Any]:
    """Execute full Role 3 & Role 4 ground-truth evaluation and return structured metrics."""
    plan_cases = json.loads(plans_path.read_text(encoding="utf-8"))
    obs_cases = json.loads(observations_path.read_text(encoding="utf-8"))
    obs_by_id = {c["test_id"]: c for c in obs_cases}

    plan_results: list[dict[str, Any]] = []
    obs_results: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []

    total_fields = 0
    matched_fields = 0
    exact_plan_matches = 0
    semantic_matches = 0
    contract_status_matches = 0

    clarification_required_total = 0
    clarification_required_correct = 0
    non_clarification_total = 0
    unnecessary_clarifications = 0

    abstention_total = 0
    abstention_correct = 0
    unsupported_claims = 0
    non_valid_total = 0

    total_latencies: list[float] = []
    stage_latencies: dict[str, list[float]] = {
        "question_understanding": [],
        "semantic_reasoning": [],
        "query_planning": [],
        "retrieval_and_validation": [],
        "answer_generation": [],
    }

    for item in plan_cases:
        tid = item["test_id"]
        question = item["question"]
        expected_status = item["expected_status"]
        expected_plan = item["expected_plan"]

        t0 = time.perf_counter()
        state = runner.run(question, extraction_mode=extraction_mode)
        total_ms = round((time.perf_counter() - t0) * 1000, 2)
        total_latencies.append(total_ms)

        for entry in state.get("trace", []):
            node = entry.get("node")
            if node in stage_latencies:
                stage_latencies[node].append(float(entry.get("duration_ms", 0.0)))

        actual_status = state["status"].value
        actual_plan = _actual_plan_fields(state)

        field_diffs: dict[str, dict[str, Any]] = {}
        case_matched = 0
        for field_name, exp_val in expected_plan.items():
            total_fields += 1
            act_val = actual_plan.get(field_name)
            if act_val == exp_val:
                matched_fields += 1
                case_matched += 1
            else:
                field_diffs[field_name] = {"expected": exp_val, "actual": act_val}

        exact_ok = len(field_diffs) == 0
        if exact_ok:
            exact_plan_matches += 1

        status_ok = actual_status == expected_status
        if status_ok:
            contract_status_matches += 1

        sem_ok = (
            actual_plan["geography"] == expected_plan["geography"]
            and actual_plan["category"] == expected_plan["category"]
            and actual_plan["measure"] == expected_plan["measure"]
            and actual_plan["period"] == expected_plan["period"]
        )
        if sem_ok:
            semantic_matches += 1

        # Clarification scoring
        if expected_status == "NEEDS_CLARIFICATION":
            clarification_required_total += 1
            if actual_status == "NEEDS_CLARIFICATION":
                clarification_required_correct += 1
        else:
            non_clarification_total += 1
            if actual_status == "NEEDS_CLARIFICATION":
                unnecessary_clarifications += 1

        # Abstention & unsupported claim scoring
        if expected_status in ("NO_DATA", "UNSUPPORTED_REQUEST", "INVALID_RESULT"):
            abstention_total += 1
            if actual_status == expected_status:
                abstention_correct += 1

        if actual_status != "VALID":
            non_valid_total += 1
            if _contains_fabricated_numeric_claim(state.get("final_answer", ""), state["status"]):
                unsupported_claims += 1

        plan_results.append(
            {
                "test_id": tid,
                "question": question,
                "expected_status": expected_status,
                "actual_status": actual_status,
                "exact_plan_match": exact_ok,
                "field_matches": f"{case_matched}/{len(expected_plan)}",
                "field_diffs": field_diffs,
                "total_ms": total_ms,
            }
        )

        if not exact_ok or not status_ok:
            failures.append(
                {
                    "test_id": tid,
                    "question": question,
                    "expected_result": {"status": expected_status, "plan": expected_plan},
                    "actual_result": {"status": actual_status, "plan": actual_plan},
                    "failed_component": "QueryPlanning" if not exact_ok else "WorkflowStatus",
                    "failure_reason": f"Field diffs: {field_diffs}" if not exact_ok else f"Status {actual_status} != {expected_status}",
                    "severity": "HIGH",
                    "suggested_correction": "Update deterministic parser or query planner rules.",
                    "passed_after_correction": False,
                }
            )

        # Role 4 Observation Evaluation
        if tid in obs_by_id:
            obs_gt = obs_by_id[tid]["expected_observation"]
            bundle = state.get("evidence_bundle")
            rec = bundle.records[0] if bundle and bundle.records else None
            answer_text = state.get("final_answer", "")

            val_ok = rec is not None and rec.value == obs_gt["expected_value"]
            prov_ok = (
                rec is not None
                and rec.observation_id == obs_gt["observation_id"]
                and rec.source_file == obs_gt["source_file"]
                and rec.release_status_display == obs_gt["release_status"]
                and rec.geography_code == obs_gt["geography"]
                and rec.sector_code == obs_gt["sector"]
                and rec.classification_code == obs_gt["category"]
                and rec.period == obs_gt["period"]
                and rec.measure_id == obs_gt["measure"]
            )
            cite_ok = (
                obs_gt["source_file"] in answer_text
                and obs_gt["observation_id"] in answer_text
                and f"{obs_gt['expected_value']:.2f}" in answer_text
            )
            obs_passed = actual_status == "VALID" and val_ok and prov_ok and cite_ok
            obs_results.append(
                {
                    "test_id": tid,
                    "passed": obs_passed,
                    "value_correct": val_ok,
                    "provenance_correct": prov_ok,
                    "citation_correct": cite_ok,
                    "actual_value": rec.value if rec else None,
                    "expected_value": obs_gt["expected_value"],
                }
            )
            if not obs_passed:
                failures.append(
                    {
                        "test_id": tid,
                        "question": question,
                        "expected_result": obs_gt,
                        "actual_result": rec.model_dump() if rec else None,
                        "failed_component": "RetrievalAndValidation",
                        "failure_reason": f"val_ok={val_ok}, prov_ok={prov_ok}, cite_ok={cite_ok}",
                        "severity": "CRITICAL",
                        "suggested_correction": "Inspect retrieval filter or evidence provenance mapping.",
                        "passed_after_correction": False,
                    }
                )

    # Graph traversal check across 3 representative COICOP nodes
    traversal_checks = [
        ("01.1.7.6", ["01", "01.1", "01.1.7"]),
        ("01.1.1.1.1.01", ["01", "01.1", "01.1.1", "01.1.1.1"]),
        ("01.2.3.0.1.01", ["01", "01.2", "01.2.3", "01.2.3.0"]),
    ]
    traversal_passed = 0
    for code, expected_anc in traversal_checks:
        anc, _ = runner.resolver._traverse_hierarchy(code, runner.resolver._try_neo4j_repo())
        if [a["canonical_code"] for a in anc] == expected_anc:
            traversal_passed += 1

    n_plans = len(plan_cases)
    n_obs = len(obs_results)
    clar_total = clarification_required_total + non_clarification_total
    clar_correct = clarification_required_correct + (non_clarification_total - unnecessary_clarifications)

    metrics = {
        "extraction_mode": extraction_mode,
        "dataset_size": {"query_plan_cases": n_plans, "observation_cases": n_obs},
        "query_plan_exact_accuracy_pct": round((exact_plan_matches / n_plans) * 100, 2) if n_plans else 0.0,
        "field_level_extraction_accuracy_pct": round((matched_fields / total_fields) * 100, 2) if total_fields else 0.0,
        "semantic_resolution_accuracy_pct": round((semantic_matches / n_plans) * 100, 2) if n_plans else 0.0,
        "graph_traversal_correctness_pct": round((traversal_passed / len(traversal_checks)) * 100, 2),
        "retrieval_contract_accuracy_pct": round((contract_status_matches / n_plans) * 100, 2) if n_plans else 0.0,
        "observation_retrieval_accuracy_pct": round(
            (sum(1 for r in obs_results if r["passed"]) / n_obs) * 100, 2
        )
        if n_obs
        else 0.0,
        "value_correctness_pct": round(
            (sum(1 for r in obs_results if r["value_correct"]) / n_obs) * 100, 2
        )
        if n_obs
        else 0.0,
        "provenance_correctness_pct": round(
            (sum(1 for r in obs_results if r["provenance_correct"]) / n_obs) * 100, 2
        )
        if n_obs
        else 0.0,
        "citation_correctness_pct": round(
            (sum(1 for r in obs_results if r["citation_correct"]) / n_obs) * 100, 2
        )
        if n_obs
        else 0.0,
        "clarification_accuracy_pct": round((clar_correct / clar_total) * 100, 2) if clar_total else 0.0,
        "abstention_correctness_pct": round((abstention_correct / abstention_total) * 100, 2)
        if abstention_total
        else 0.0,
        "unsupported_answer_rate_pct": round((unsupported_claims / n_plans) * 100, 2) if n_plans else 0.0,
        "unsupported_answer_definition": "Proportion of all evaluated responses where a non-VALID status contains a fabricated numerical CPI claim.",
        "latency_ms": {
            "avg_total_ms": round(sum(total_latencies) / len(total_latencies), 2) if total_latencies else 0.0,
            "p95_total_ms": _percentile(total_latencies, 95),
            "stage_avg_ms": {
                k: round(sum(v) / len(v), 2) if v else 0.0 for k, v in stage_latencies.items()
            },
        },
    }

    return {
        "metrics": metrics,
        "plan_results": plan_results,
        "observation_results": obs_results,
        "failures": failures,
    }


def compare_extraction_modes(
    runner: CPIWorkflowRunner,
    plans_path: Path = GROUND_TRUTH_PLANS_PATH,
) -> dict[str, Any]:
    """Compare deterministic vs Qwen3-assisted vs Qwen3-schema on query-plan extraction."""
    ollama_status = check_ollama_status()
    modes: list[ExtractionMode] = ["deterministic", "qwen3_assisted", "qwen3_schema"]
    comparisons: list[dict[str, Any]] = []

    if not ollama_status.get("available"):
        det_eval = evaluate_suite(runner, plans_path=plans_path, extraction_mode="deterministic")
        comparisons.append(
            {
                "mode": "deterministic",
                "executed": True,
                "ollama_used": False,
                "exact_plan_accuracy_pct": det_eval["metrics"]["query_plan_exact_accuracy_pct"],
                "field_accuracy_pct": det_eval["metrics"]["field_level_extraction_accuracy_pct"],
                "avg_total_ms": det_eval["metrics"]["latency_ms"]["avg_total_ms"],
                "fallback_count": 0,
            }
        )
        for m in ("qwen3_assisted", "qwen3_schema"):
            comparisons.append(
                {
                    "mode": m,
                    "executed": False,
                    "ollama_used": False,
                    "reason": f"Ollama unavailable ({ollama_status.get('error', 'NotRunning')}); deterministic fallback verified separately in guardrail tests.",
                }
            )
    else:
        for m in modes:
            res = evaluate_suite(runner, plans_path=plans_path, extraction_mode=m)
            comparisons.append(
                {
                    "mode": m,
                    "executed": True,
                    "ollama_used": True,
                    "exact_plan_accuracy_pct": res["metrics"]["query_plan_exact_accuracy_pct"],
                    "field_accuracy_pct": res["metrics"]["field_level_extraction_accuracy_pct"],
                    "avg_total_ms": res["metrics"]["latency_ms"]["avg_total_ms"],
                }
            )

    return {"ollama_status": ollama_status, "mode_comparisons": comparisons}


def generate_evaluation_reports(
    runner: CPIWorkflowRunner,
    output_dir: Path = EVALUATION_DIR,
) -> dict[str, Any]:
    """Run evaluation suite, mode comparison, and write JSON + Markdown evaluation reports."""
    output_dir.mkdir(parents=True, exist_ok=True)
    suite_eval = evaluate_suite(runner)
    mode_cmp = compare_extraction_modes(runner)

    test_files = sorted(output_dir.glob("test_*.py"))
    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "test_accounting": {
            "planned_test_modules": 7,
            "implemented_test_modules": len(test_files),
            "executed_ground_truth_cases": len(suite_eval["plan_results"]),
            "passed_ground_truth_cases": sum(
                1
                for r in suite_eval["plan_results"]
                if r["exact_plan_match"] and r["actual_status"] == r["expected_status"]
            ),
            "failed_ground_truth_cases": len(suite_eval["failures"]),
            "skipped_modes": [m["mode"] for m in mode_cmp["mode_comparisons"] if not m["executed"]],
        },
        "metrics": suite_eval["metrics"],
        "mode_comparisons": mode_cmp,
        "plan_results": suite_eval["plan_results"],
        "observation_results": suite_eval["observation_results"],
        "failures": suite_eval["failures"],
    }

    (output_dir / "evaluation_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    m = suite_eval["metrics"]
    lat = m["latency_ms"]
    md_lines = [
        "# CPI Intelligence — Gate 7 Evaluation Report",
        "",
        f"- **Generated (UTC):** `{report['generated_at_utc']}`",
        f"- **Query-Plan Ground Truth Cases:** `{m['dataset_size']['query_plan_cases']}`",
        f"- **Observation Ground Truth Cases:** `{m['dataset_size']['observation_cases']}`",
        f"- **Failures Recorded:** `{len(suite_eval['failures'])}`",
        "",
        "## 1. Measured Core Metrics (Deterministic Baseline)",
        "",
        "| Metric | Measured Value |",
        "|---|---:|",
        f"| Query-Plan Exact Accuracy | {m['query_plan_exact_accuracy_pct']}% |",
        f"| Field-Level Extraction Accuracy | {m['field_level_extraction_accuracy_pct']}% |",
        f"| Semantic Resolution Accuracy | {m['semantic_resolution_accuracy_pct']}% |",
        f"| Graph Traversal Correctness | {m['graph_traversal_correctness_pct']}% |",
        f"| Retrieval Contract Accuracy (All 20 Cases) | {m['retrieval_contract_accuracy_pct']}% |",
        f"| Observation Retrieval Accuracy (10 Verified Records) | {m['observation_retrieval_accuracy_pct']}% |",
        f"| Value Correctness | {m['value_correctness_pct']}% |",
        f"| Provenance Correctness | {m['provenance_correctness_pct']}% |",
        f"| Citation Correctness | {m['citation_correctness_pct']}% |",
        f"| Clarification Accuracy | {m['clarification_accuracy_pct']}% |",
        f"| Abstention Correctness | {m['abstention_correctness_pct']}% |",
        f"| Unsupported-Answer Rate | {m['unsupported_answer_rate_pct']}% |",
        "",
        "## 2. Measured Latency (ms)",
        "",
        f"- **Average Total Latency:** `{lat['avg_total_ms']} ms`",
        f"- **P95 Total Latency:** `{lat['p95_total_ms']} ms`",
        f"- **Stage Averages:** `{lat['stage_avg_ms']}`",
        "",
        "## 3. Model Selection Comparison (`Deterministic` vs. `Qwen3 4B`)",
        "",
        "| Mode | Executed | Ollama Used | Exact Plan Accuracy | Field Accuracy | Notes |",
        "|---|---|---|---:|---:|---|",
    ]
    for mc in mode_cmp["mode_comparisons"]:
        if mc["executed"]:
            md_lines.append(
                f"| `{mc['mode']}` | Yes | {mc['ollama_used']} | {mc['exact_plan_accuracy_pct']}% | {mc['field_accuracy_pct']}% | Avg {mc['avg_total_ms']} ms |"
            )
        else:
            md_lines.append(
                f"| `{mc['mode']}` | Skipped | False | — | — | {mc.get('reason', 'Unavailable')} |"
            )

    md_lines.extend(["", "## 4. Failure Analysis", ""])
    if not suite_eval["failures"]:
        md_lines.append("No failures detected across the executed ground-truth suite.")
    else:
        for f in suite_eval["failures"]:
            md_lines.append(f"- **{f['test_id']}** ({f['failed_component']}): {f['failure_reason']}")

    (output_dir / "evaluation_report.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    return report
