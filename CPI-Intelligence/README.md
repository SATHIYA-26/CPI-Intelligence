# CPI Intelligence — Evidence-Aware, Semantic-Guided Statistical Retrieval Engine

**CPI Intelligence** is an end-to-end statistical intelligence platform over MoSPI eSankhyiki Consumer Price Index (CPI) data (`Base Year 2024 = 100`). It resolves natural-language CPI questions using a verified ontology and Neo4j knowledge graph, executes parameterized SQL queries against PostgreSQL, validates retrieved evidence and provenance, and explicitly clarifies ambiguities or abstains when data is missing.

## Architecture Overview

- **Layer A — Data Foundation:** Profiles, cleans, validates, and loads MoSPI CPI datasets into PostgreSQL with source lineage and stable observation identifiers.
- **Layer B — Semantic Layer:** Maps CPI concepts to SKOS, RDF Data Cube, PROV-O, and DCAT; defines a YAML + Pydantic CPI ontology; and powers alias resolution and COICOP hierarchy traversal in Neo4j.
- **Layer C — Information Retrieval (Primary Contribution):** A 5-role LangGraph workflow (Question Understanding, Semantic Reasoning, Query Planning, Retrieval & Evidence Validation, Answer Generation) exposed via FastAPI and a React + TypeScript UI, backed by a dual-level ground-truth evaluation suite.

## Current Project Status

- **Completed:** **Gate 0** (repository assessment & phased plan) and **Gate 1 — Layer A** (automated profiling reports, data dictionary, PostgreSQL schema, Alembic migrations, deterministic `observation_id` & lineage loader, and automated tests).
- **Next:** **Gate 2 — Layer B** (SKOS / RDF Data Cube / PROV-O / DCAT mappings, YAML + Pydantic CPI ontology, official aliases, and semantic rules).

## Directory Layout

```text
CPI-Intelligence/
├── PROJECT_MASTER_REFERENCE.md   # Authoritative architecture, data, ontology, eval & setup reference
├── README.md                     # Project overview and quick start
├── docker-compose.yml            # PostgreSQL 16 + Neo4j 5 services
├── pytest.ini                    # Pytest root & test path configuration
├── requirements.txt              # Python dependencies
├── .env.example                  # Environment variable template
├── backend/                      # Core config, DB ORM, data pipeline (and future semantic/retrieval/API)
├── data/
│   ├── raw/cpi/                  # 10 MoSPI CPI CSV files (7,265 raw rows)
│   └── processed/                # cpi_master.csv (7,042 rows) & cpi_lineage_manifest.csv (7,265 rows)
├── database/                     # Alembic configuration and schema migrations
├── docs/                         # Data dictionary and database schema documentation
├── reports/data_profile/         # Automated JSON & Markdown profiling/quality reports
├── scripts/                      # CLI entry points (inspect_data.py, validate_data.py, run_pipeline.py)
├── tests/                        # Automated test suites (test_layer_a.py)
├── evaluation/                   # Ground truth & evaluation suite (Gate 7)
└── frontend/                     # React + TypeScript + Tailwind + Recharts UI (Gate 8)
```

## Quick Start & Tests (Windows PowerShell)

```powershell
cd D:\Internship-New-Venture\CPI-Intelligence

# Run Gate 1 automated tests (isolated SQLite test engine)
pytest tests/test_layer_a.py -v

# Run CLI inspection, validation, and profiling
python scripts/inspect_data.py
python scripts/validate_data.py
python scripts/run_pipeline.py --profile-only
```

For full architectural decisions, database schema, phase gates, and setup instructions, see [PROJECT_MASTER_REFERENCE.md](file:///D:/Internship-New-Venture/CPI-Intelligence/PROJECT_MASTER_REFERENCE.md).
