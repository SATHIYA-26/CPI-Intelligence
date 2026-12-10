# Layer B — Semantic Intelligence Service

## 1. Purpose

[semantic.py](file:///D:/Internship-New-Venture/CPI-Intelligence/backend/semantic.py) bridges natural-language statistical terms and the exact identifiers used by Layer C query planning.

## 2. Resolution Capabilities

1. **Exact & Alias Resolution:** Maps canonical codes/labels and verified aliases (`"tn"` → `TAMIL_NADU`, `"headline cpi"` → `CPI_GENERAL`, `"pulses"` → `01.1.7.6`) using Neo4j (`GraphRepository`) with deterministic ontology lookup.
2. **Ambiguity Guarding:** Never silently collapses ambiguous terms (`"food inflation"`, `"food prices"`, `"cpi value"`, `"tea"`, `"rice"`, `"milk"`, or labels shared across multiple COICOP levels like `"Eggs"`). Emits `AMBIGUOUS_CONCEPT` with candidate IDs and clarification prompts.
3. **Sector Uncertainty Preservation:** When `sector` is omitted and multiple sectors exist (e.g., `All India` has `COMBINED`, `RURAL`, `URBAN`), preserves `sector_id = None`, populates `sector_candidates`, and emits `RESOLVED_WITH_AMBIGUITY`.
4. **Unsupported Concept Rejection:** Unknown geographies (e.g., `"Maharashtra"`) or categories outside the supplied CSVs (e.g., `"Fuel"`) return `UNSUPPORTED_CONCEPT` without inventing codes.
5. **Hierarchy & Observation Pointer Lookup:** Returns COICOP ancestor/child context and matching `observation_id` / `postgres_id` references without duplicating numerical values.

## 3. Neo4j Failure & Fallback Behaviour

If Neo4j is unreachable or throws a connection error:
- `graph_available` is set to `False` and `backend_used` is recorded as `"ontology_postgres_fallback"`.
- A clear warning discloses that graph traversal fell back to the validated YAML ontology and PostgreSQL metadata (`geographies`, `sectors`, `classifications`, `time_periods`, `cpi_observations`).
- Unverified fuzzy matching is never used.
