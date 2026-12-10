# CPI Intelligence — Gate 7 Evaluation Report

- **Generated (UTC):** `2026-12-10T15:22:23.581978+00:00`
- **Query-Plan Ground Truth Cases:** `20`
- **Observation Ground Truth Cases:** `10`
- **Failures Recorded:** `0`

## 1. Measured Core Metrics (Deterministic Baseline)

| Metric | Measured Value |
|---|---:|
| Query-Plan Exact Accuracy | 100.0% |
| Field-Level Extraction Accuracy | 100.0% |
| Semantic Resolution Accuracy | 100.0% |
| Graph Traversal Correctness | 100.0% |
| Retrieval Contract Accuracy (All 20 Cases) | 100.0% |
| Observation Retrieval Accuracy (10 Verified Records) | 100.0% |
| Value Correctness | 100.0% |
| Provenance Correctness | 100.0% |
| Citation Correctness | 100.0% |
| Clarification Accuracy | 100.0% |
| Abstention Correctness | 100.0% |
| Unsupported-Answer Rate | 0.0% |

## 2. Measured Latency (ms)

- **Average Total Latency:** `43.23 ms`
- **P95 Total Latency:** `51.07 ms`
- **Stage Averages:** `{'question_understanding': 2.57, 'semantic_reasoning': 24.07, 'query_planning': 0.05, 'retrieval_and_validation': 18.55, 'answer_generation': 0.02}`

## 3. Model Selection Comparison (`Deterministic` vs. `Qwen3 4B`)

| Mode | Executed | Ollama Used | Exact Plan Accuracy | Field Accuracy | Notes |
|---|---|---|---:|---:|---|
| `deterministic` | Yes | False | 100.0% | 100.0% | Avg 41.53 ms |
| `qwen3_assisted` | Skipped | False | — | — | Ollama unavailable (ConnectTimeout); deterministic fallback verified separately in guardrail tests. |
| `qwen3_schema` | Skipped | False | — | — | Ollama unavailable (ConnectTimeout); deterministic fallback verified separately in guardrail tests. |

## 4. Failure Analysis

No failures detected across the executed ground-truth suite.
