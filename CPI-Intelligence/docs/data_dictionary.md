# CPI Intelligence — Data Dictionary & Transformation Guide

## 1. Raw Source Schema (All 10 MoSPI CSV Files)

| Source Column | Raw Type | Nullable | Description | Standardization / Transformation |
|---|---|---|---|---|
| `base_year` | integer | No | CPI base year (`2024`) | Preserved as `int64` (`2024`) |
| `series` | string | No | MoSPI CPI series (`Current`) | Trimmed string; used in `observation_id` |
| `year` | integer | No | Observation calendar year (`2026`) | Preserved as `int64` |
| `month` | string | No | Calendar month name (`January`–`October`) | Mapped to `month_num` (`1`–`10`), `period_code` (`YYYY-MM`), `period_date` (`YYYY-MM-01`) |
| `state` | string | No | Geography (`All India`, `Tamil Nadu`) | Normalized to `geography_code` (`ALL_INDIA`, `TAMIL_NADU`) |
| `sector` | string | No | Population sector (`Combined`, `Rural`, `Urban`) | Normalized to `sector_code` (`COMBINED`, `RURAL`, `URBAN`) |
| `division` | string | No | Top-level division (`CPI (General)` or `Food and beverages`) | Preserved; `CPI (General)` maps to canonical code `CPI_GENERAL` |
| `group` | string | Yes | COICOP Group (e.g., `Food`, `Beverages`) | Null for `headline` & `division` levels |
| `class` | string | Yes | COICOP Class (17 distinct) | Null for `headline`, `division`, `group` levels |
| `sub_class` | string | Yes | COICOP Sub-class (50 distinct) | Null above `sub_class` level |
| `item` | string | Yes | Item-level product/service (148 distinct) | Null above `item` level |
| `code` | string | Yes | Official MoSPI COICOP code (`01`..`01.3.0.0.2.01`) | Read explicitly as string to preserve leading zeros (`01`); `NULL` for `CPI (General)` |
| `index` | float | No | CPI Index level (`Base 2024 = 100`) | Stored as `Numeric(10, 2)` in `cpi_observations.index_value` |
| `inflation` | float | No | Year-on-year inflation rate (`%`) | Stored as `Numeric(10, 2)` in `cpi_observations.inflation_rate` |
| `imputation` | string | Yes | Source imputation flag (`N` for item rows, `NULL` for aggregates) | Preserved verbatim |

## 2. Derived Columns in `data/processed/cpi_master.csv`

| Column | Example | Purpose |
|---|---|---|
| `observation_id` | `OBS_2024_CURRENT_2026-10_ALL_INDIA_COMBINED_CPI_GENERAL` | Deterministic, stable identifier linking Neo4j concepts to PostgreSQL records |
| `month_num` | `10` | Numeric month (`1`–`12`) for chronological sorting |
| `period_code` | `2026-10` | ISO year-month identifier |
| `period_date` | `2026-10-01` | First-of-month SQL `DATE` representation |
| `geography_code` | `ALL_INDIA` | Canonical geography identifier |
| `sector_code` | `COMBINED` | Canonical sector identifier |
| `hierarchy_level` | `headline`, `division`, `group`, `class`, `sub_class`, `item` | Prevents accidental double-counting across aggregate and leaf rows |
| `canonical_code` | `CPI_GENERAL`, `01`, `01.1.1.1.1.01` | Non-null classification code across all levels |
| `official_label` | `Rice`, `Food and beverages`, `CPI (General)` | Most specific non-null label for the row |
| `source_release_status` | `unknown` | Reflects absence of a release-status column in the raw CSVs |
| `reference_release_status` | `provisional`, `final`, `unknown` | Captures release status documented in `Layer_C_Design_Note_Updated.pdf` (`2026-10` provisional, `2026-09` final) |

## 3. Deduplication & Lineage Policy

1. Across the 10 CSV files (`7,265` raw rows), `223` rows are exact duplicates caused by 4 smaller monthly snapshots overlapping the full Jan–Oct 2026 files (`0` value conflicts).
2. Files are ordered with broader longitudinal datasets first (`all_india_all_sectors_food_2026_jan_oct.csv`, `all_india_combined_general_2026_jan_oct.csv`, `tamil_nadu_combined_general_2026_jan_oct.csv`).
3. `cpi_observations` stores the `7,042` unique observations; `data_lineage` preserves **all `7,265`** raw file-row references (`is_primary_record = True/False`).
