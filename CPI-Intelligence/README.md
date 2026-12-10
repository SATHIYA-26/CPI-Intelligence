# CPI Intelligence — Evidence-Aware, Semantic-Guided Statistical Retrieval Engine

**CPI Intelligence** is an end-to-end statistical intelligence platform over MoSPI eSankhyiki Consumer Price Index (CPI) data (`Base Year 2024 = 100`). It resolves natural-language CPI questions using a verified ontology and Neo4j knowledge graph, executes parameterized SQL queries against PostgreSQL, validates retrieved evidence and provenance, and explicitly clarifies ambiguities or abstains when data is missing.

## Architecture Overview

- **Layer A — Data Foundation:** Profiles, cleans, validates, and loads MoSPI CPI datasets into PostgreSQL with source lineage and stable observation identifiers.
- **Layer B — Semantic Layer:** Maps CPI concepts to SKOS, RDF Data Cube, PROV-O, and DCAT; defines a YAML + Pydantic CPI ontology; and powers alias resolution and COICOP hierarchy traversal in Neo4j.
- **Layer C — Information Retrieval (Primary Contribution):** A 5-role LangGraph workflow (Question Understanding, Semantic Reasoning, Query Planning, Retrieval & Evidence Validation, Answer Generation) exposed via FastAPI and a React + TypeScript UI, backed by a dual-level ground-truth evaluation suite.

## Current Project Status

- **Completed:** Initial data ingestion from source Excel files into 10 descriptive CSVs (`data/raw/cpi/`), initial validation/consolidation prototype (`data/processed/cpi_master.csv`), and **Gate 0** repository assessment and phased implementation plan.
- **Next:** **Gate 1 (Layer A)** — configuration/environment setup, automated profiling reports (`reports/data_profile/`), PostgreSQL schema & migrations, and reproducible database loading.

## Current Directory Layout

```text
CPI-Intelligence/
├── PROJECT_MASTER_REFERENCE.md   # Authoritative architecture, data, ontology, eval & setup reference
├── README.md                     # Project overview and quick start
├── requirements.txt              # Python dependencies
├── data/
│   ├── raw/cpi/                  # 10 MoSPI CPI CSV files (7,265 raw rows)
│   └── processed/cpi_master.csv  # Consolidated deduplicated dataset (7,042 rows)
├── tools/                        # Data inspection, validation, and consolidation scripts
├── database/                     # PostgreSQL schema, migrations, and loaders (Gate 1)
├── agents/                       # LangGraph 5-role workflow modules (Gate 6)
├── backend/                      # FastAPI application and retrieval engine (Gates 5–8)
├── evaluation/                   # Ground truth, test suites, and eval reports (Gate 7)
└── frontend/                     # React + TypeScript + Tailwind + Recharts UI (Gate 8)
```

## Quick Start (Current Baseline)

```powershell
cd CPI-Intelligence
python tools/inspect_data.py
python tools/validate_data.py
python tools/clean_and_consolidate.py
```

For full architectural decisions, data inventory, phase gates, and setup instructions, see [PROJECT_MASTER_REFERENCE.md](file:///D:/Internship-New-Venture/CPI-Intelligence/PROJECT_MASTER_REFERENCE.md).
