# PROJECT MASTER REFERENCE — Semantic-Enhanced CPI Intelligence Platform

> **Positioning:** An evidence-aware, semantic-guided statistical retrieval engine that understands statistical meaning, retrieves exact MoSPI CPI observations, verifies that the evidence supports the answer, and knows when to clarify or abstain.

**Last Updated:** Gate 0 (Repository Inspection & Implementation Plan)  
**Primary Engineering Focus:** Layer C — Information Retrieval (supported by Layer A Data Foundation and Layer B Semantic Layer)

---

## 1. Project Overview

- **Project Name:** CPI Intelligence (`CPI-Intelligence`)
- **Problem Statement:** Natural-language questions about official Consumer Price Index (CPI) statistics often contain implicit or ambiguous dimensions (geography, sector, category, reference period, or index vs. inflation measure). Unconstrained LLM-to-SQL or naive RAG pipelines risk inventing numbers, silently guessing missing filters, confusing index levels with year-on-year inflation rates, or failing silently on missing data.
- **Objective:** Build an end-to-end, evidence-aware statistical retrieval platform over supplied MoSPI eSankhyiki CPI datasets (Base Year `2024 = 100`) that resolves domain terminology via a verified ontology and Neo4j knowledge graph, executes parameterized SQL over PostgreSQL, validates retrieved evidence before answering, and evaluates query-plan and observation accuracy against manually verified ground truth.
- **Target Users:** Economists, policy analysts, researchers, journalists, and general users seeking verifiable Indian CPI statistics without needing SQL or statistical schema expertise.
- **Scope:** Supplied MoSPI CPI 2026 (`Jan`–`Oct 2026`, `base_year = 2024`, `series = Current`) covering `All India` and `Tamil Nadu` across `CPI (General)` and `Food and beverages`.
- **Primary Contribution:** Layer C (controlled query planning, approved parameterized retrieval functions, deterministic evidence validation, bounded LangGraph orchestration, adaptive clarification/abstention, and dual-level evaluation).

---

## 2. Problem & Motivation

1. **Multi-dimensional statistical keys:** Every CPI observation is uniquely defined by `(base_year, series, year, month, state, sector, classification/hierarchy, measure)`. Omitting even one dimension (such as `sector` or `state`) can match multiple distinct records.
2. **Index vs. Inflation distinction:** `index` is a dimensionless price level (`2024 = 100`), whereas `inflation` is a percentage rate (`%`). Confusing the two invalidates any statistical answer.
3. **Classification hierarchy integrity:** MoSPI CPI Food & Beverages follows a 5-tier COICOP hierarchy (`division -> group -> class -> sub_class -> item`). Parent aggregates cannot be naively summed from or conflated with child items, and hierarchy does not imply causation.
4. **Source traceability & release status:** Users must see exact provenance (`source_file`, `observation_id`, `period`, `release_status`), and missing values or unsupported periods must trigger honest abstention rather than fabricated figures.

---

## 3. Three-Layer Architecture

```text
MoSPI CPI Source Files (10 CSVs, Base Year 2024)
        |
        v
[Layer A — Data Foundation]
  Cleaning, profiling, validation -> PostgreSQL (numerical truth + lineage + stable observation IDs)
        |
        | Stable concept/observation IDs & metadata
        v
[Layer B — Semantic Layer]
  SKOS / RDF Data Cube / PROV-O / DCAT + YAML/Pydantic Ontology -> Neo4j Knowledge Graph
        |
        | Canonical concept IDs, hierarchy, aliases, ambiguity signals
        v
[Layer C — Information Retrieval Engine (Primary Contribution)]
  FastAPI + 5-Role LangGraph Workflow:
    1. Question Understanding -> 2. Semantic Reasoning (Neo4j) -> 3. Query Planning (Typed)
    -> 4. Retrieval & Evidence Validation (Parameterized SQL on PostgreSQL) -> 5. Answer Generation
        |
        v
React + TypeScript UI (Overview, Ask CPI, Explore Data, Trends, Compare, About Data)
```

### Architecture Comparison vs. Supplied Design Note (`Layer_C_Design_Note_Updated.pdf`)

During Gate 0 inspection, `Layer_C_Design_Note_Updated.pdf` was found in the workspace root (`D:\Internship-New-Venture\Layer_C_Design_Note_Updated.pdf`). Two other visual reference diagrams mentioned in the master prompt (Layer B semantic architecture diagram and Overall Layer A/B/C integration diagram) were not present in the workspace.

Key architectural differences reconciled between `Layer_C_Design_Note_Updated.pdf` and the Master Build specification:

| Aspect | `Layer_C_Design_Note_Updated.pdf` | Target Platform Architecture (Adopted) | Resolution / Rationale |
|---|---|---|---|
| **Layer A & B Scope** | Treated Layer A onboarding and Layer B ontology/Neo4j as out-of-scope | Implements lightweight, source-driven Layer A (PostgreSQL + lineage) and Layer B (standards mapping + YAML/Pydantic ontology + Neo4j) strictly to feed Layer C | Preserves Layer C as primary contribution without over-engineering Layers A/B |
| **5-Role Workflow** | (1) Question Understanding -> (2) Query Planning -> (3) Retrieval -> (4) Validation -> (5) Answer Generation | (1) Question Understanding -> (2) Semantic Reasoning -> (3) Query Planning -> (4) Retrieval & Evidence Validation -> (5) Answer Generation | Explicitly integrates Layer B semantic resolution before deterministic query planning |
| **LLM Selection** | OpenAI GPT-6 Luna or Qwen3 | Local Qwen3 4B via Ollama (RTX 4060 8 GB VRAM) benchmarked against deterministic rules | Ensures reproducible local inference and empirical LLM vs. rule-based evaluation |
| **Release Status Metadata** | Explicitly labels `Oct 2026` as `provisional` and `Sep 2026` as `final` | Source CSVs contain `series = Current` and no `release_status` column | Store `unknown` when absent in CSV metadata; preserve assignment reference release labels explicitly with provenance note |

---

## 4. Repository Inventory & Environment Baseline (Gate 0)

### 4.1 Current Files in `CPI-Intelligence/`
- `data/raw/cpi/` — 10 standardized-name CSV files exported from MoSPI Excel files (`7,265` raw rows total)
- `data/processed/cpi_master.csv` — Early consolidated prototype CSV (`7,042` unique rows after removing `223` exact snapshot overlaps; `0` conflicts)
- `tools/inspect_data.py` — Initial CSV inspection script
- `tools/validate_data.py` — Initial schema/bounds/conflict validation script
- `tools/clean_and_consolidate.py` — Initial cleaning & consolidation script
- `requirements.txt` — Currently contains `pandas>=2.0.0` and `numpy>=1.26.0`
- Empty scaffold directories: `agents/`, `backend/`, `database/`, `evaluation/`, `frontend/`
- Git status: Not initialized (`git` repository not yet created)

### 4.2 Local Runtime Baseline
- **Available:** Python `3.13.14`, Node.js `v24.17.0`, npm `11.13.0`, Docker `29.6.1`, `fastapi 0.137.1`, `uvicorn 0.49.0`, `pydantic 2.13.4`, `SQLAlchemy 2.0.51`, `alembic 1.18.5`, `psycopg2-binary 2.9.12`, `pandas 3.0.3`, `numpy 2.5.1`, `PyYAML 6.0.3`, `pytest 9.1.1`.
- **Missing / To Install in Later Phases:** `langgraph`, `neo4j`, `psycopg` (v3), `rdflib`; local `psql` and `ollama` binaries are not on `PATH` (Docker Compose will provide reproducible PostgreSQL and Neo4j containers; Ollama integration will include graceful fallback/timeout handling).

---

## 5. Data Engineering Details (Verified Source Snapshot)

All 10 CSV files in `data/raw/cpi/` share 15 columns (`base_year`, `series`, `year`, `month`, `state`, `sector`, `division`, `group`, `class`, `sub_class`, `item`, `code`, `index`, `inflation`, `imputation`):

| File | Rows | State | Sector(s) | Division | Months (2026) |
|---|---:|---|---|---|---|
| `all_india_combined_general_2026_oct.csv` | 1 | All India | Combined | CPI (General) | Oct |
| `all_india_combined_general_2026_sep_oct.csv` | 2 | All India | Combined | CPI (General) | Sep–Oct |
| `all_india_combined_food_2026_sep.csv` | 219 | All India | Combined | Food and beverages | Sep |
| `tamil_nadu_combined_food_2026_sep_oct.csv` | 432 | Tamil Nadu | Combined | Food and beverages | Sep–Oct |
| `tamil_nadu_combined_general_2026_oct.csv` | 1 | Tamil Nadu | Combined | CPI (General) | Oct |
| `all_india_urban_general_2026_jan_oct.csv` | 10 | All India | Urban | CPI (General) | Jan–Oct |
| `all_india_rural_general_2026_jan_oct.csv` | 10 | All India | Rural | CPI (General) | Jan–Oct |
| `all_india_all_sectors_food_2026_jan_oct.csv` | 6,570 | All India | Rural, Urban, Combined | Food and beverages | Jan–Oct |
| `all_india_combined_general_2026_jan_oct.csv` | 10 | All India | Combined | CPI (General) | Jan–Oct |
| `tamil_nadu_combined_general_2026_jan_oct.csv` | 10 | Tamil Nadu | Combined | CPI (General) | Jan–Oct |

### Verified Source Characteristics & Limitations
- **Hierarchy depth:** `headline` (`40`), `division` (`32`), `group` (`96` — 3 groups: `Food`, `Beverages`, `Services for processing primary goods for food`), `class` (`544` — 17 unique), `sub_class` (`1,600` — 50 unique), `item` (`4,730` — 148 unique).
- **Coverage gap:** `Tamil Nadu` only has `Combined` sector (`CPI (General)` for Jan–Oct 2026; `Food and beverages` for Sep–Oct 2026). Queries asking for Tamil Nadu Rural/Urban or Tamil Nadu Food before Sep 2026 must return `NO_DATA` cleanly.
- **Benchmark Observations Verified in Source Data:**
  - All India · Combined · CPI (General) · Oct 2026: `index = 110.05`, `inflation = 6.09%`
  - All India · Combined · CPI (General) · Sep 2026: `index = 109.49`, `inflation = 5.54%`
  - All India · Combined · Food and beverages (`01`) · Oct 2026: `index = 112.78`, `inflation = 8.51%`
  - Tamil Nadu · Combined · CPI (General) · Oct 2026: `index = 111.01`, `inflation = 7.29%`

---

## 6. Architectural Trade-Offs (First-Principles Decisions)

1. **PostgreSQL vs. Neo4j:** PostgreSQL holds all numerical observations, lineage, and exact filter dimensions; Neo4j holds semantic concepts, aliases, COICOP hierarchies, and stable PostgreSQL observation/concept pointers (`postgres_id` / `observation_id`). *Trade-off:* Two datastores add operational setup via Docker Compose, mitigated by clear boundary separation and deterministic fallback when Neo4j is unavailable.
2. **Deterministic Rules vs. LLM (`Qwen3 4B`):** Deterministic Python handles alias resolution, query planning, SQL parameterization, evidence validation, and math checks; Qwen3 4B (via Ollama) is scoped to natural-language extraction and optional phrasing, validated by Pydantic and benchmarked against a deterministic-only baseline.
3. **One LangGraph State Machine vs. Five Independent Agents:** A single typed LangGraph workflow guarantees bounded retries, deterministic conditional routing (`NEEDS_CLARIFICATION`, `NO_DATA`, `TOOL_ERROR`, `INVALID_RESULT`, `VALID`), and full execution traces.
4. **Controlled Modular Monolith:** Kept inside `CPI-Intelligence/` with FastAPI + React/TypeScript + Docker Compose (`postgres` + `neo4j`) without microservices or unnecessary message brokers.

---

## 7. Phased Implementation Plan & Gates

| Gate | Phase | Key Deliverables | Status |
|---|---|---|---|
| **Gate 0** | Repository Inspection & Plan | Repository inventory, data baseline, architecture reconciliation, `PROJECT_MASTER_REFERENCE.md`, `README.md` | **In Progress (Current)** |
| **Gate 1** | Phase 1 & 2: Layer A (Data + PostgreSQL) | `.env.example`, `docker-compose.yml`, automated profiling (`reports/data_profile/`), data dictionary, PostgreSQL schema + migrations + ORM + lineage + stable IDs, loader + tests | Pending |
| **Gate 2** | Phase 3 & 4: Layer B (Standards + Ontology) | SKOS / RDF Data Cube / PROV-O / DCAT mappings, `ontology/cpi_ontology.yaml`, Pydantic validation, official aliases, semantic rules + tests | Pending |
| **Gate 3** | Phase 5: Neo4j Knowledge Graph | Idempotent graph loader, Cypher query repository, stable PostgreSQL ID links, cycle/integrity validation tests | Pending |
| **Gate 4** | Phase 6: Semantic Intelligence | Deterministic semantic resolution service, alias & hierarchy traversal, ambiguity detection, structured semantic context, Neo4j fallback | Pending |
| **Gate 5** | Phase 7: Layer C Retrieval Engine | Typed query plans, allow-listed parameterized SQL retrieval functions, evidence bundles, uniqueness/null/provenance/release-status validators | Pending |
| **Gate 6** | Phase 8: 5-Role LangGraph Workflow | Shared typed state, 5 coordinated nodes, conditional routing, bounded retries, observability traces, Ollama/deterministic fallback | Pending |
| **Gate 7** | Phase 9: Evaluation & Guardrails | Manual query-plan & observation ground truth, Cases A–P guardrail tests, metrics calculator, `evaluation_report.json` & `.md` | Pending |
| **Gate 8** | Phase 10 & 11: FastAPI + React UI | Versioned REST endpoints (`/api/v1/*`), responsive React + TypeScript + Tailwind + Recharts UI (Overview, Ask CPI, Explore, Trends, Compare, About Data), Vitest + API tests | Pending |
| **Gate 9** | Phase 12: Integration & Readiness | Full end-to-end verification, final `PROJECT_MASTER_REFERENCE.md` update, demo & deployment verification | Pending |

---

## 8. Setup, API, UI, Evaluation & Future Sections (Skeleton for Subsequent Phases)

> The following sections will be populated with verified implementation details, schemas, commands, and measured test metrics as each phase gate completes:
> - **Section 9:** Database Schema, ER Diagram & Lineage Specification *(Gate 1)*
> - **Section 10:** Semantic Standards Mapping & CPI Ontology Reference *(Gate 2)*
> - **Section 11:** Neo4j Knowledge Graph & Semantic Resolution Service *(Gates 3–4)*
> - **Section 12:** Layer C Retrieval Functions, Evidence Validator & LangGraph Workflow *(Gates 5–6)*
> - **Section 13:** Ground Truth, Evaluation Metrics & Failure Analysis *(Gate 7)*
> - **Section 14:** FastAPI Endpoints & React UI Guide *(Gate 8)*
> - **Section 15:** Model Selection Benchmarks (`Deterministic` vs. `Qwen3 4B`) *(Gates 6–7)*
> - **Section 16:** Windows PowerShell Setup, Demonstration Guide & Presentation Summary *(Gate 9)*
> - **Section 17:** Implemented vs. Planned Functionality & Known Limitations *(Updated every Gate)*
