# CPI Intelligence — System Architecture

## 1. Three-Layer Modular Monolith

1. **Layer A — Data Foundation (`backend/data_pipeline.py`, `backend/database.py`, `database/migrations/`):**
   - Profiles, validates, standardizes, and loads all 10 MoSPI CSV files into PostgreSQL (`7,042` unique observations, `7,265` raw lineage records).
   - Generates deterministic `observation_id`s (`OBS_{base_year}_{series}_{period}_{geo}_{sector}_{code}`) used as stable cross-database anchors.
2. **Layer B — Semantic Layer (`ontology/`, `backend/ontology_models.py`, `backend/graph.py`, `backend/semantic.py`):**
   - Maps concepts to W3C SKOS, RDF Data Cube, PROV-O, and DCAT (`ontology/sample_cpi_semantic.ttl`).
   - Validates `220` COICOP/headline concepts, `37` unambiguous aliases, `11` ambiguous phrases, and `10` non-causal semantic rules via Pydantic.
   - Populates Neo4j with concepts and lightweight `StatisticalObservation` pointers (zero numerical duplication) and exposes `SemanticResolver` with audited PostgreSQL/ontology fallback.
3. **Layer C — Information Retrieval (`backend/evidence.py`, `backend/query_planner.py`, `backend/retrieval.py`, `backend/validation.py`, `backend/agents.py`, `backend/workflow.py`):**
   - Coordinates 5 roles in LangGraph (`Question Understanding -> Semantic Reasoning -> Query Planning -> Retrieval & Evidence Validation -> Answer Generation`).
   - Restricts SQL execution strictly to `9` parameterized Python retrieval functions, validates every record before Answer Generation, and routes ambiguities/missing data/errors cleanly.
4. **Delivery & Evaluation (`backend/main.py`, `backend/evaluation.py`, `frontend/`):**
   - FastAPI `/api/v1/*` endpoints, React + TypeScript + Tailwind + Recharts UI, and dual ground-truth evaluation (`evaluation/`).
