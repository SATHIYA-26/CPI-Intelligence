# PostgreSQL Database Schema & Setup (Layer A)

## 1. Entity-Relationship Overview

```mermaid
erDiagram
    geographies ||--o{ cpi_observations : "geography_id"
    sectors ||--o{ cpi_observations : "sector_id"
    classifications ||--o{ cpi_observations : "classification_id"
    classifications ||--o{ classifications : "parent_classification_id"
    time_periods ||--o{ cpi_observations : "period_id"
    datasets ||--o{ cpi_observations : "dataset_id"
    datasets ||--o{ data_lineage : "dataset_id"
    cpi_observations ||--o{ data_lineage : "observation_id"
```

## 2. Core Tables

- **`geographies`** (`2` rows): `ALL_INDIA` (`country`), `TAMIL_NADU` (`state`).
- **`sectors`** (`3` rows): `COMBINED`, `RURAL`, `URBAN`.
- **`classifications`** (`220` rows): `CPI_GENERAL` (`headline`) + `219` Food & Beverages COICOP nodes (`division`, `group`, `class`, `sub_class`, `item`) with self-referencing `parent_classification_id`.
- **`time_periods`** (`10` rows): `2026-01` through `2026-10`.
- **`datasets`** (`10` rows): One metadata record per source CSV file.
- **`cpi_observations`** (`7,042` rows): Numerical truth (`index_value` as `Numeric(10, 2)`, `inflation_rate` as `Numeric(10, 2)`), unique natural business-key constraint `(base_year, series, geography_id, sector_id, classification_id, period_id)`, and unique stable `observation_id`.
- **`data_lineage`** (`7,265` rows): Maps every `(source_filename, source_row_number)` to its `observation_id` and records primary vs. duplicate-snapshot status.

## 3. Setup & Migration Commands (Windows PowerShell)

```powershell
cd CPI-Intelligence

# 1. Start PostgreSQL (host port 5433 -> container 5432 to avoid local Windows 5432 conflict)
docker compose up -d postgres

# 2. Apply Alembic migrations
alembic -c database/alembic.ini upgrade head

# 3. Profile, clean, and load data into PostgreSQL
python scripts/run_pipeline.py
```
