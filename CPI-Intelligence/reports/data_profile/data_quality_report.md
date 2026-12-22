# Data Quality & Consistency Report (Layer A)

## Summary of Checks

- **Schema consistency:** All `11` CSV files share the exact 15 expected columns.
- **Missing required dimensions (`base_year`, `series`, `year`, `month`, `state`, `sector`, `division`):** `0` nulls across all `114997` rows.
- **Missing numerical measures (`index`, `inflation`):** `0` nulls across all `114997` rows.
- **Missing hierarchy metadata (`group`, `class`, `sub_class`, `item`, `code`):** Expected structural nulls at aggregate levels (`CPI (General)` headline rows have `code = NULL`; `Food and beverages` parent levels have null child columns).
- **Intra-file duplicates:** `0` across all `11` files.
- **Cross-file overlaps:** `4451` exact overlapping rows across smaller monthly snapshots (`cpi_709`, `cpi_710`, `cpi_711`, `cpi_713` equivalents), with **`212` conflicting values**.

## Known Source Limitations & Unresolved Metadata Gaps

1. **Absent `release_status` column in CSVs:** Raw CSVs contain `series = 'Current'` with no provisional/final indicator. `source_release_status` is stored as `'unknown'`, while `reference_release_status` records `'provisional'` (Oct 2026) and `'final'` (Sep 2026) as documented in `Layer_C_Design_Note_Updated.pdf`.
2. **Tamil Nadu partial coverage:** `Tamil Nadu` is only present for `Combined` sector (`CPI (General)` Jan–Oct 2026; `Food and beverages` Sep–Oct 2026). `Rural` and `Urban` breakdowns are only available for `All India`.
3. **Code segment jump between Sub-class and Item:** `sub_class` codes have 4 dot-segments (e.g., `01.1.1.1`) whereas `item` codes have 6 dot-segments (e.g., `01.1.1.1.1.01`). Parent lookup therefore matches explicit hierarchy columns (`division`, `group`, `class`, `sub_class`) rather than naive last-segment string truncation.
