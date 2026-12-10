# Layer B — Neo4j Knowledge Graph Architecture

## 1. Responsibility Boundary (PostgreSQL vs. Neo4j)

- **PostgreSQL (`cpi_observations`)** stores all numerical CPI observations (`index_value`, `inflation_rate`) and source-row lineage.
- **Neo4j** stores semantic concepts (`StatisticalIndicator`, `CPIClassification`, `Measure`, `Geography`, `Sector`, `TimePeriod`, `Dataset`, `Alias`, `AmbiguousTerm`) and lightweight `StatisticalObservation` pointer nodes carrying `observation_id` and `postgres_id` — **never** numerical index or inflation values.

## 2. Node Types & Relationships

- `(StatisticalIndicator)-[:HAS_CLASSIFICATION]->(CPIClassification)` (`CPI_GENERAL`, `01`)
- `(CPIClassification)-[:HAS_SUBCATEGORY / :HAS_CHILD]->(CPIClassification)` and inverse `[:HAS_PARENT]`
- `(CPIClassification | Geography | Sector | Measure | StatisticalIndicator)-[:HAS_ALIAS]->(Alias)`
- `(AmbiguousTerm)-[:CANDIDATE_CONCEPT]->(CPIClassification | Measure)`
- `(CPIClassification)-[:HAS_OBSERVATION]->(StatisticalObservation)`
- `(StatisticalObservation)-[:MEASURED_FOR]->(Geography)`
- `(StatisticalObservation)-[:HAS_SECTOR]->(Sector)`
- `(StatisticalObservation)-[:HAS_REFERENCE_PERIOD]->(TimePeriod)`
- `(StatisticalObservation)-[:DERIVED_FROM]->(Dataset)`

## 3. Build & Validate Commands (Windows PowerShell)

```powershell
cd D:\Internship-New-Venture\CPI-Intelligence
docker compose up -d neo4j
python scripts/build_graph.py
pytest tests/test_layer_b_graph.py -v
```
