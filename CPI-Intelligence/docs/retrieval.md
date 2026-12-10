# Layer C — Controlled Retrieval & Evidence Validation

## 1. Architecture Boundaries

- **No Unrestricted SQL:** LLMs never generate raw SQL. [query_planner.py](file:///D:/Internship-New-Venture/CPI-Intelligence/backend/query_planner.py) selects only from the `9` allow-listed functions in [retrieval.py](file:///D:/Internship-New-Venture/CPI-Intelligence/backend/retrieval.py).
- **Typed Parameterized Execution:** Every retrieval function uses SQLAlchemy ORM `select(...)` with bound parameters over PostgreSQL `cpi_observations` joined to `geographies`, `sectors`, `classifications`, `time_periods`, `datasets`, and `data_lineage`.
- **Evidence-First Validation:** [validation.py](file:///D:/Internship-New-Venture/CPI-Intelligence/backend/validation.py) validates every retrieval result before Answer Generation is allowed.

## 2. Approved Retrieval Functions (`9`)

1. `get_cpi_observation` — Single-period exact observation lookup.
2. `get_cpi_by_geography` — Multi-geography comparison for a fixed period, sector, and category.
3. `get_cpi_by_category` — Multi-category lookup or hierarchy slice.
4. `get_cpi_by_sector` — Multi-sector breakdown (`Combined`, `Rural`, `Urban`).
5. `get_historical_cpi` — Chronological series within an optional period window.
6. `compare_cpi_periods` — Explicit multi-month comparison (`percentage_points` for inflation, `index_points` + `%` change for index).
7. `get_cpi_trend` — Chronological time series for charting and trend summaries.
8. `get_available_periods` — Supported period discovery.
9. `get_available_categories` — Supported classification discovery.

## 3. Canonical Response Statuses

| Status | Meaning |
|---|---|
| `VALID` | Retrieved evidence passed filter, unit, null, duplicate, conflict, and provenance checks |
| `NEEDS_CLARIFICATION` | Missing filter, ambiguous phrase, or multiple matching sectors require user input |
| `NO_DATA` | Parameterized SQL query succeeded cleanly with `0` matching rows |
| `INVALID_RESULT` | Null numeric measure, measure/unit mismatch, filter mismatch, or conflicting duplicate records |
| `TOOL_ERROR` | Database connection or SQL execution exception (never disguised as `NO_DATA`) |
| `UNSUPPORTED_REQUEST` | Causal claim, unmapped category/geography, or malformed period |
