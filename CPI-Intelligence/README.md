# CPI Intelligence — Evidence-Aware, Semantic-Guided Statistical Retrieval Engine

**CPI Intelligence** is an end-to-end statistical intelligence platform over MoSPI eSankhyiki Consumer Price Index (CPI) data (`Base Year 2024 = 100`). It resolves natural-language CPI questions using a verified ontology and Neo4j knowledge graph, executes parameterized SQL queries against PostgreSQL, validates retrieved evidence and provenance, and explicitly clarifies ambiguities or abstains when data is missing.

## Three-Layer Architecture

- **Layer A — Data Foundation:** Automated profiling, cleaning, validation, and idempotent loading into **PostgreSQL** (`7,042` unique observations + `7,265` source-row lineage records with deterministic `observation_id`s).
- **Layer B — Semantic Layer:** SKOS, RDF Data Cube, PROV-O, and DCAT mappings; a Pydantic-validated YAML ontology (`220` classifications, `37` aliases, `11` guarded ambiguous phrases, `10` non-causal semantic rules); and a **Neo4j** knowledge graph + audited fallback resolver.
- **Layer C — Information Retrieval (Primary Contribution):** A 5-role **LangGraph** workflow (`Question Understanding -> Semantic Reasoning -> Query Planning -> Retrieval & Evidence Validation -> Answer Generation`) restricted to `9` allow-listed parameterized SQL functions, exposed through **FastAPI** (`/api/v1/*`) and a responsive **React + TypeScript + Tailwind + Recharts** dashboard, verified by dual ground-truth evaluation.

## Project Status

All **10 gates (Gate 0 – Gate 9)** are implemented and verified:
- **Evaluation (`deterministic` baseline against live PostgreSQL 16 + Neo4j 5):** `100.0%` query-plan exact accuracy (`20/20`), `100.0%` observation & provenance accuracy (`10/10`), `0.0%` unsupported-answer rate, `43.23 ms` avg latency. *(Live `qwen3:4b` benchmarking is skipped when local Ollama is offline; timeout fallback is verified.)*
- **Automated Tests:** `36/36` Python tests (`tests/` + `evaluation/`) and `3/3` Vitest UI tests passing; production Vite TypeScript build verified.

## Quick Start (Windows PowerShell)

```powershell
cd D:\Internship-New-Venture\CPI-Intelligence

# 1. Start PostgreSQL (5433) and Neo4j (7474 / 7687)
docker compose up -d --wait postgres neo4j

# 2. Apply migrations, load PostgreSQL, validate ontology, and build Neo4j graph
alembic -c database/alembic.ini upgrade head
python scripts/run_pipeline.py
python scripts/generate_ontology.py
python scripts/build_graph.py

# 3. Start Backend API & Frontend UI
uvicorn backend.main:app --reload --port 8000
Push-Location frontend ; npm run dev
```

## Verification & Evaluation Commands

```powershell
cd D:\Internship-New-Venture\CPI-Intelligence
python scripts/run_evaluation.py
python scripts/verify_e2e.py
pytest -v
Push-Location frontend ; npm test ; npm run build ; Pop-Location
```

For complete architecture trade-offs, database ER schema, ontology mappings, evaluation methodology, and demo guide, see [PROJECT_MASTER_REFERENCE.md](file:///D:/Internship-New-Venture/CPI-Intelligence/PROJECT_MASTER_REFERENCE.md).
