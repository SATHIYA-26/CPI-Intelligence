# Gate 7 — Ground Truth, Metrics & Guardrail Evaluation

## 1. Dual Ground Truth Design

1. **Role 3 Query-Plan Ground Truth ([ground_truth.json](file:///D:/Internship-New-Venture/CPI-Intelligence/evaluation/ground_truth.json)):** `20` curated CPI test questions with manually verified expected structured plans (`indicator`, `geography`, `sector`, `category`, `measure`, `period`, `operation`, `function_name`) and expected system status.
2. **Role 4 Observation Ground Truth ([ground_truth_observations.json](file:///D:/Internship-New-Venture/CPI-Intelligence/evaluation/ground_truth_observations.json)):** `10` answerable observation contracts verified directly against `cpi_master.csv` (`expected_value`, `release_status`, `source_file`, `observation_id`).

## 2. Evaluation Metrics ([evaluation.py](file:///D:/Internship-New-Venture/CPI-Intelligence/backend/evaluation.py))

- **Query-Plan Exact Accuracy:** Percentage of cases where all 8 plan fields match ground truth.
- **Field-Level Extraction Accuracy:** Percentage of individual plan fields matching ground truth.
- **Observation Retrieval / Value / Provenance / Citation Correctness:** Verifies exact numerical value, `observation_id`, `source_file`, `release_status`, and answer citation on every observation case.
- **Clarification & Abstention Accuracy:** Verifies clarifying on ambiguous questions (`Case A`, `Case C`), abstaining on `NO_DATA` / `UNSUPPORTED_REQUEST`, and avoiding unnecessary clarifications.
- **Unsupported-Answer Rate:** Percentage of evaluated cases where a non-`VALID` response emits a fabricated numerical claim (`0.0%` expected).
- **Latency:** Average total, P95 total, and per-stage averages across the 5 workflow nodes.

## 3. Running Evaluation & Tests (Windows PowerShell)

```powershell
cd D:\Internship-New-Venture\CPI-Intelligence
python scripts/run_evaluation.py
pytest evaluation/ -v
```
