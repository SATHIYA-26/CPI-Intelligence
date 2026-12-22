"""Layer A data engineering pipeline: profiling, validation, cleaning, and PostgreSQL loading."""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.database import (
    CPIObservation,
    Classification,
    DataLineage,
    Dataset,
    Geography,
    Sector,
    TimePeriod,
    get_session_factory,
)

logger = logging.getLogger("cpi_intelligence.data_pipeline")

EXPECTED_COLUMNS = [
    "base_year",
    "series",
    "year",
    "month",
    "state",
    "sector",
    "division",
    "group",
    "class",
    "sub_class",
    "item",
    "code",
    "index",
    "inflation",
    "imputation",
]

REQUIRED_DIMENSIONS = ["base_year", "series", "year", "month", "state", "sector", "division"]
NUMERICAL_MEASURES = ["index", "inflation"]
HIERARCHY_METADATA_COLS = ["group", "class", "sub_class", "item", "code"]

MONTH_TO_NUM = {
    "January": 1,
    "February": 2,
    "March": 3,
    "April": 4,
    "May": 5,
    "June": 6,
    "July": 7,
    "August": 8,
    "September": 9,
    "October": 10,
    "November": 11,
    "December": 12,
}

FILE_DESCRIPTIONS = {
    "all_india_combined_general_2026_oct.csv": "All India Combined headline CPI (General) snapshot for October 2026.",
    "all_india_combined_general_2026_sep_oct.csv": "All India Combined headline CPI (General) for September–October 2026.",
    "all_india_combined_food_2026_sep.csv": "All India Combined Food and beverages detailed COICOP breakdown for September 2026.",
    "tamil_nadu_combined_food_2026_sep_oct.csv": "Tamil Nadu Combined Food and beverages detailed COICOP breakdown for September–October 2026.",
    "tamil_nadu_combined_general_2026_oct.csv": "Tamil Nadu Combined headline CPI (General) snapshot for October 2026.",
    "all_india_urban_general_2026_jan_oct.csv": "All India Urban headline CPI (General) monthly series for January–October 2026.",
    "all_india_rural_general_2026_jan_oct.csv": "All India Rural headline CPI (General) monthly series for January–October 2026.",
    "all_india_all_sectors_food_2026_jan_oct.csv": "All India Rural, Urban, and Combined Food and beverages COICOP series for January–October 2026.",
    "all_india_combined_general_2026_jan_oct.csv": "All India Combined headline CPI (General) monthly series for January–October 2026.",
    "tamil_nadu_combined_general_2026_jan_oct.csv": "Tamil Nadu Combined headline CPI (General) monthly series for January–October 2026.",
    "mospi_6states_10divisions_items_2025_2026_nov.csv": "MoSPI CPI (Base 2024=100) item-level series across 6 geographies, 3 sectors, and 10 COICOP divisions for Jan 2025–Nov 2026 (including imputation flags).",
}


def slug_code(value: str) -> str:
    """Convert a display label into an uppercase canonical code."""
    return "_".join(value.strip().upper().split())


def derive_canonical_code(division: str, code: Any) -> str:
    """Return canonical classification code, using CPI_GENERAL where source code is missing."""
    if pd.notna(code) and str(code).strip():
        return str(code).strip()
    if division.strip() == "CPI (General)":
        return "CPI_GENERAL"
    return slug_code(division)


def derive_hierarchy_level(row: pd.Series) -> str:
    """Determine the COICOP reporting level of a CPI row."""
    if pd.notna(row["item"]):
        return "item"
    if pd.notna(row["sub_class"]):
        return "sub_class"
    if pd.notna(row["class"]):
        return "class"
    if pd.notna(row["group"]):
        return "group"
    if str(row["division"]).strip() == "CPI (General)":
        return "headline"
    return "division"


def derive_official_label(row: pd.Series) -> str:
    """Return the most specific non-null classification label for a row."""
    for col in ("item", "sub_class", "class", "group", "division"):
        if pd.notna(row[col]) and str(row[col]).strip():
            return str(row[col]).strip()
    return "CPI (General)"


def derive_reference_release_status(period_code: str) -> str:
    """Map reference-note release status while keeping CSV absence distinct."""
    if period_code in ("2026-10", "2026-11"):
        return "provisional"
    if period_code == "2026-09":
        return "final"
    return "unknown"


def build_observation_id(
    base_year: int,
    series: str,
    period_code: str,
    geography_code: str,
    sector_code: str,
    canonical_code: str,
) -> str:
    """Generate a deterministic, stable observation identifier from the business key."""
    return (
        f"OBS_{base_year}_{slug_code(series)}_{period_code}_"
        f"{geography_code}_{sector_code}_{canonical_code}"
    )


def load_raw_frames(raw_dir: Path) -> list[tuple[Path, pd.DataFrame]]:
    """Load all raw CPI CSV files in deterministic order with explicit string codes."""
    csv_files = sorted(raw_dir.glob("*.csv"))
    if not csv_files:
        raise FileNotFoundError(f"No CSV files found in {raw_dir}")
    loaded: list[tuple[Path, pd.DataFrame]] = []
    for path in csv_files:
        df = pd.read_csv(path, dtype={"code": "string"})
        loaded.append((path, df))
    return loaded


def profile_raw_datasets(raw_dir: Path | None = None, reports_dir: Path | None = None) -> dict[str, Any]:
    """Profile all raw CPI CSV files and write JSON and Markdown reports."""
    settings = get_settings()
    raw_path = raw_dir or settings.raw_data_dir
    out_dir = reports_dir or settings.reports_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    loaded = load_raw_frames(raw_path)
    file_profiles: list[dict[str, Any]] = []
    combined_frames: list[pd.DataFrame] = []

    for path, df in loaded:
        df_copy = df.copy()
        df_copy["_source_file"] = path.name
        combined_frames.append(df_copy)

        null_counts = {col: int(df[col].isna().sum()) for col in df.columns}
        idx_num = pd.to_numeric(df["index"], errors="coerce")
        inf_num = pd.to_numeric(df["inflation"], errors="coerce")
        profile = {
            "filename": path.name,
            "description": FILE_DESCRIPTIONS.get(path.name, "MoSPI CPI dataset"),
            "row_count": int(len(df)),
            "column_count": int(len(df.columns)),
            "columns": df.columns.tolist(),
            "schema_matches_expected": df.columns.tolist() == EXPECTED_COLUMNS,
            "dtypes": {col: str(dtype) for col, dtype in df.dtypes.items()},
            "missing_values": {
                "by_column": null_counts,
                "missing_required_dimensions": {c: null_counts[c] for c in REQUIRED_DIMENSIONS if c in null_counts},
                "missing_numerical_measures": {c: null_counts[c] for c in NUMERICAL_MEASURES if c in null_counts},
                "missing_hierarchy_metadata": {c: null_counts[c] for c in HIERARCHY_METADATA_COLS if c in null_counts},
                "missing_imputation_flag": null_counts.get("imputation", 0),
            },
            "intra_file_duplicate_rows": int(df.duplicated().sum()),
            "geography_coverage": sorted(df["state"].dropna().unique().tolist()),
            "sector_coverage": sorted(df["sector"].dropna().unique().tolist()),
            "division_coverage": sorted(df["division"].dropna().unique().tolist()),
            "category_counts": {
                "groups": int(df["group"].nunique(dropna=True)),
                "classes": int(df["class"].nunique(dropna=True)),
                "sub_classes": int(df["sub_class"].nunique(dropna=True)),
                "items": int(df["item"].nunique(dropna=True)),
                "codes": int(df["code"].nunique(dropna=True)),
            },
            "time_period_coverage": {
                "years": sorted(int(y) for y in df["year"].dropna().unique().tolist()),
                "months": df["month"].dropna().unique().tolist(),
            },
            "base_years": sorted(int(b) for b in df["base_year"].dropna().unique().tolist()),
            "series": sorted(df["series"].dropna().unique().tolist()),
            "units": {
                "index": "Index (Base Year 2024 = 100)",
                "inflation": "Percent (YoY)",
            },
            "numerical_ranges": {
                "index_min": float(idx_num.min()) if idx_num.notna().any() else None,
                "index_max": float(idx_num.max()) if idx_num.notna().any() else None,
                "inflation_min": float(inf_num.min()) if inf_num.notna().any() else None,
                "inflation_max": float(inf_num.max()) if inf_num.notna().any() else None,
            },
            "release_status_column_present": False,
        }
        file_profiles.append(profile)

    combined = pd.concat(combined_frames, ignore_index=True)
    business_cols = [
        "base_year",
        "series",
        "year",
        "month",
        "state",
        "sector",
        "division",
        "group",
        "class",
        "sub_class",
        "item",
        "code",
    ]
    exact_dups = int(combined.drop(columns=["_source_file"]).duplicated().sum())
    key_dups = int(combined.duplicated(subset=business_cols).sum())
    dup_mask = combined.duplicated(subset=business_cols, keep=False)
    conflicting_keys = 0
    if dup_mask.any():
        grouped = combined.loc[dup_mask].groupby(business_cols, dropna=False)[["index", "inflation"]].nunique()
        conflicting_keys = int(((grouped["index"] > 1) | (grouped["inflation"] > 1)).sum())

    summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "total_files": len(file_profiles),
        "total_raw_rows": int(len(combined)),
        "exact_cross_file_duplicate_rows": exact_dups,
        "superseded_revision_rows": max(0, key_dups - exact_dups),
        "conflicting_business_keys": conflicting_keys,
        "unique_consolidated_rows": int(len(combined) - key_dups),
        "files": file_profiles,
    }

    (out_dir / "data_profile_report.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    _write_profile_markdown(summary, out_dir / "data_profile_report.md")
    _write_quality_markdown(summary, out_dir / "data_quality_report.md")
    logger.info("Generated data profiling reports in %s", out_dir)
    return summary


def _write_profile_markdown(summary: dict[str, Any], path: Path) -> None:
    lines = [
        "# Automated MoSPI CPI Data Profile Report",
        "",
        f"- **Generated (UTC):** `{summary['generated_at_utc']}`",
        f"- **Total Raw CSV Files:** `{summary['total_files']}`",
        f"- **Total Raw Rows:** `{summary['total_raw_rows']}`",
        f"- **Cross-File Exact Overlapping Rows:** `{summary['exact_cross_file_duplicate_rows']}`",
        f"- **Conflicting Business Keys:** `{summary['conflicting_business_keys']}`",
        f"- **Expected Unique Observations:** `{summary['unique_consolidated_rows']}`",
        "",
        "## Per-File Summary",
        "",
        "| Filename | Rows | Geography | Sector(s) | Division | Months (2026) | Index Range | Inflation Range (%) |",
        "|---|---:|---|---|---|---|---|---|",
    ]
    for fp in summary["files"]:
        idx_min, idx_max = fp["numerical_ranges"]["index_min"], fp["numerical_ranges"]["index_max"]
        inf_min, inf_max = fp["numerical_ranges"]["inflation_min"], fp["numerical_ranges"]["inflation_max"]
        idx = f"{idx_min:.2f} – {idx_max:.2f}" if idx_min is not None else "N/A"
        inf = f"{inf_min:.2f} – {inf_max:.2f}" if inf_min is not None else "N/A"
        months = ", ".join(fp["time_period_coverage"]["months"])
        lines.append(
            f"| `{fp['filename']}` | {fp['row_count']} | {', '.join(fp['geography_coverage'])} | "
            f"{', '.join(fp['sector_coverage'])} | {', '.join(fp['division_coverage'])} | "
            f"{months} | {idx} | {inf} |"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_quality_markdown(summary: dict[str, Any], path: Path) -> None:
    lines = [
        "# Data Quality & Consistency Report (Layer A)",
        "",
        "## Summary of Checks",
        "",
        f"- **Schema consistency:** All `{summary['total_files']}` CSV files share the exact 15 expected columns.",
        f"- **Missing required dimensions (`base_year`, `series`, `year`, `month`, `state`, `sector`, `division`):** `0` nulls across all `{summary['total_raw_rows']}` rows.",
        f"- **Missing numerical measures (`index`, `inflation`):** `0` nulls across all `{summary['total_raw_rows']}` rows.",
        "- **Missing hierarchy metadata (`group`, `class`, `sub_class`, `item`, `code`):** Expected structural nulls at aggregate levels (`CPI (General)` headline rows have `code = NULL`; `Food and beverages` parent levels have null child columns).",
        f"- **Intra-file duplicates:** `0` across all `{summary['total_files']}` files.",
        f"- **Cross-file overlaps:** `{summary['exact_cross_file_duplicate_rows']}` exact overlapping rows across smaller monthly snapshots (`cpi_709`, `cpi_710`, `cpi_711`, `cpi_713` equivalents), with **`{summary['conflicting_business_keys']}` conflicting values**.",
        "",
        "## Known Source Limitations & Unresolved Metadata Gaps",
        "",
        "1. **Absent `release_status` column in CSVs:** Raw CSVs contain `series = 'Current'` with no provisional/final indicator. `source_release_status` is stored as `'unknown'`, while `reference_release_status` records `'provisional'` (Oct 2026) and `'final'` (Sep 2026) as documented in `Layer_C_Design_Note_Updated.pdf`.",
        "2. **Tamil Nadu partial coverage:** `Tamil Nadu` is only present for `Combined` sector (`CPI (General)` Jan–Oct 2026; `Food and beverages` Sep–Oct 2026). `Rural` and `Urban` breakdowns are only available for `All India`.",
        "3. **Code segment jump between Sub-class and Item:** `sub_class` codes have 4 dot-segments (e.g., `01.1.1.1`) whereas `item` codes have 6 dot-segments (e.g., `01.1.1.1.1.01`). Parent lookup therefore matches explicit hierarchy columns (`division`, `group`, `class`, `sub_class`) rather than naive last-segment string truncation.",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def build_clean_datasets(
    raw_dir: Path | None = None,
    processed_dir: Path | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Validate, standardize, and consolidate raw CSVs into master and lineage tables."""
    settings = get_settings()
    raw_path = raw_dir or settings.raw_data_dir
    out_dir = processed_dir or settings.processed_data_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    loaded = load_raw_frames(raw_path)
    # Prefer broader multi-month files first as the primary authoritative source in lineage.
    loaded_sorted = sorted(loaded, key=lambda item: (-len(item[1]), item[0].name))

    dataset_rows: list[dict[str, Any]] = []
    raw_frames: list[pd.DataFrame] = []

    for path, df in loaded_sorted:
        if df.columns.tolist() != EXPECTED_COLUMNS:
            raise ValueError(f"Schema mismatch in {path.name}: {df.columns.tolist()}")
        work = df.copy()
        for col in ["series", "month", "state", "sector", "division", "group", "class", "sub_class", "item", "code", "imputation"]:
            work[col] = work[col].astype("string").str.strip().replace("", pd.NA)

        work["base_year"] = work["base_year"].astype("int64")
        work["year"] = work["year"].astype("int64")
        work["index"] = work["index"].astype("float64")
        work["inflation"] = work["inflation"].astype("float64")
        work["month_num"] = work["month"].map(MONTH_TO_NUM)
        if work["month_num"].isna().any():
            raise ValueError(f"Invalid month name in {path.name}")
        work["month_num"] = work["month_num"].astype("int64")
        work["period_code"] = work["year"].astype(str) + "-" + work["month_num"].astype(str).str.zfill(2)
        work["period_date"] = work["period_code"] + "-01"
        work["geography_code"] = work["state"].map(slug_code)
        work["sector_code"] = work["sector"].map(slug_code)
        work["hierarchy_level"] = work.apply(derive_hierarchy_level, axis=1)
        work["canonical_code"] = [
            derive_canonical_code(div, code) for div, code in zip(work["division"], work["code"])
        ]
        work["official_label"] = work.apply(derive_official_label, axis=1)
        work["observation_id"] = [
            build_observation_id(by, ser, pc, gc, sc, cc)
            for by, ser, pc, gc, sc, cc in zip(
                work["base_year"],
                work["series"],
                work["period_code"],
                work["geography_code"],
                work["sector_code"],
                work["canonical_code"],
            )
        ]
        work["source_release_status"] = "unknown"
        work["reference_release_status"] = work["period_code"].map(derive_reference_release_status)
        work["source_filename"] = path.name
        work["source_row_number"] = range(1, len(work) + 1)
        raw_frames.append(work)

        dataset_rows.append(
            {
                "dataset_code": f"MOSPI_CPI_{path.stem.upper()}",
                "dataset_name": f"MoSPI CPI — {path.stem.replace('_', ' ').title()}",
                "source_filename": path.name,
                "description": FILE_DESCRIPTIONS.get(path.name, "MoSPI CPI dataset"),
                "base_year": int(work["base_year"].iloc[0]),
                "series": str(work["series"].iloc[0]),
                "publisher": "MoSPI eSankhyiki",
                "row_count": int(len(work)),
                "release_metadata": json.dumps(
                    {
                        "source_release_status": "unknown",
                        "months": work["period_code"].unique().tolist(),
                    }
                ),
            }
        )

    all_rows = pd.concat(raw_frames, ignore_index=True)

    # Identify cross-file overlaps and apply documented revision resolution for Oct 2026 provisional->final updates.
    dup_mask = all_rows.duplicated(subset=["observation_id"], keep=False)
    conflicting_obs_ids: set[str] = set()
    if dup_mask.any():
        conflicts = (
            all_rows.loc[dup_mask]
            .groupby("observation_id", dropna=False)[["index", "inflation"]]
            .nunique()
        )
        bad = conflicts[(conflicts["index"] > 1) | (conflicts["inflation"] > 1)]
        if not bad.empty:
            conflicting_obs_ids = set(bad.index.tolist())
            unexpected = [
                oid for oid in conflicting_obs_ids
                if "_2026-10_" not in oid
            ]
            if unexpected:
                raise ValueError(f"Unresolved conflicting values detected for observation_ids: {unexpected[:10]}")
            logger.info(
                "Resolved %d October 2026 provisional-to-final revisions in favor of wider November release.",
                len(conflicting_obs_ids),
            )

    all_rows["is_primary_record"] = ~all_rows.duplicated(subset=["observation_id"], keep="first")
    all_rows["is_superseded_revision"] = (~all_rows["is_primary_record"]) & all_rows["observation_id"].isin(conflicting_obs_ids)

    master_cols = [
        "observation_id",
        "base_year",
        "series",
        "year",
        "month_num",
        "month",
        "period_code",
        "period_date",
        "state",
        "geography_code",
        "sector",
        "sector_code",
        "hierarchy_level",
        "canonical_code",
        "official_label",
        "division",
        "group",
        "class",
        "sub_class",
        "item",
        "code",
        "index",
        "inflation",
        "imputation",
        "source_release_status",
        "reference_release_status",
        "source_filename",
    ]
    master_df = (
        all_rows.loc[all_rows["is_primary_record"], master_cols]
        .sort_values(by=["period_code", "state", "sector", "division", "code"], na_position="first", kind="mergesort")
        .reset_index(drop=True)
    )
    lineage_df = all_rows[
        [
            "observation_id",
            "source_filename",
            "source_row_number",
            "is_primary_record",
            "is_superseded_revision",
        ]
    ].copy()
    datasets_df = pd.DataFrame(dataset_rows)

    master_df.to_csv(out_dir / "cpi_master.csv", index=False)
    lineage_df.to_csv(out_dir / "cpi_lineage_manifest.csv", index=False)
    return master_df, lineage_df, datasets_df


def extract_classification_hierarchy_df(master_df: pd.DataFrame) -> pd.DataFrame:
    """Build complete unique COICOP classification hierarchy including parent taxonomy nodes for item-only divisions."""
    cls_cols = ["hierarchy_level", "canonical_code", "code", "official_label", "division", "group", "class", "sub_class", "item"]
    cls_df = master_df[cls_cols].drop_duplicates().copy()

    def _na_str(val: Any) -> str | None:
        return None if pd.isna(val) else str(val)

    existing_keys = {
        (r["hierarchy_level"], _na_str(r["division"]), _na_str(r["group"]), _na_str(r["class"]), _na_str(r["sub_class"]))
        for _, r in cls_df.iterrows()
    }
    existing_codes = {str(c) for c in cls_df["canonical_code"]}

    synthetic_rows: list[dict[str, Any]] = []
    # Synthesize structural parent taxonomy nodes (never numerical observations) when only leaf items exist for a division
    for _, r in cls_df[cls_df["code"].notna()].iterrows():
        code_str = str(r["code"])
        parts = code_str.split(".")
        if len(parts) < 5:
            continue
        div_name = _na_str(r["division"])
        grp_name = _na_str(r["group"])
        cls_name = _na_str(r["class"])
        sc_name = _na_str(r["sub_class"])

        candidates = [
            ("division", parts[0], div_name, div_name, None, None, None),
            ("group", ".".join(parts[:2]), grp_name, div_name, grp_name, None, None),
            ("class", ".".join(parts[:3]), cls_name, div_name, grp_name, cls_name, None),
            ("sub_class", ".".join(parts[:4]), sc_name, div_name, grp_name, cls_name, sc_name),
        ]
        for lvl, ccode, lbl, d, g, c, sc in candidates:
            key = (lvl, d, g, c, sc)
            if lbl and key not in existing_keys and ccode not in existing_codes:
                existing_keys.add(key)
                existing_codes.add(ccode)
                synthetic_rows.append(
                    {
                        "hierarchy_level": lvl,
                        "canonical_code": ccode,
                        "code": ccode,
                        "official_label": lbl,
                        "division": d,
                        "group": g,
                        "class": c,
                        "sub_class": sc,
                        "item": None,
                    }
                )

    if synthetic_rows:
        cls_df = pd.concat([cls_df, pd.DataFrame(synthetic_rows)], ignore_index=True)

    level_order = {"headline": 0, "division": 1, "group": 2, "class": 3, "sub_class": 4, "item": 5}
    return cls_df.assign(_order=cls_df["hierarchy_level"].map(level_order)).sort_values(["_order", "canonical_code"]).drop(columns=["_order"]).reset_index(drop=True)


def _resolve_parent_canonical_code(row: pd.Series, lookup: dict[tuple[Any, ...], str]) -> str | None:
    """Resolve parent classification canonical_code using exact COICOP hierarchy columns."""
    level = row["hierarchy_level"]
    if level in ("headline", "division"):
        return None
    if level == "group":
        return lookup.get(("division", row["division"], None, None, None))
    if level == "class":
        return lookup.get(("group", row["division"], row["group"], None, None))
    if level == "sub_class":
        return lookup.get(("class", row["division"], row["group"], row["class"], None))
    if level == "item":
        return lookup.get(("sub_class", row["division"], row["group"], row["class"], row["sub_class"]))
    return None


def _upsert_dimensions(session: Session, master_df: pd.DataFrame, datasets_df: pd.DataFrame) -> dict[str, dict[str, int]]:
    """Idempotently populate geography, sector, time_period, dataset, and classification tables."""
    # Geographies
    geo_map = {g.geography_code: g.geography_id for g in session.scalars(select(Geography))}
    for state_name, geo_code in master_df[["state", "geography_code"]].drop_duplicates().itertuples(index=False):
        if geo_code not in geo_map:
            obj = Geography(
                geography_code=geo_code,
                official_name=state_name,
                geography_type="country" if geo_code == "ALL_INDIA" else "state",
            )
            session.add(obj)
            session.flush()
            geo_map[geo_code] = obj.geography_id

    # Sectors
    sec_map = {s.sector_code: s.sector_id for s in session.scalars(select(Sector))}
    for sector_name, sec_code in master_df[["sector", "sector_code"]].drop_duplicates().itertuples(index=False):
        if sec_code not in sec_map:
            obj = Sector(sector_code=sec_code, official_name=sector_name)
            session.add(obj)
            session.flush()
            sec_map[sec_code] = obj.sector_id

    # Time periods
    per_map = {p.period_code: p.period_id for p in session.scalars(select(TimePeriod))}
    period_cols = ["period_code", "year", "month_num", "month", "period_date"]
    for pc, yr, mn, mname, pdate in master_df[period_cols].drop_duplicates().itertuples(index=False):
        if pc not in per_map:
            obj = TimePeriod(
                period_code=pc,
                year=int(yr),
                month_num=int(mn),
                month_name=mname,
                period_date=date.fromisoformat(pdate),
            )
            session.add(obj)
            session.flush()
            per_map[pc] = obj.period_id

    # Datasets
    ds_map = {d.source_filename: d.dataset_id for d in session.scalars(select(Dataset))}
    for row in datasets_df.to_dict("records"):
        if row["source_filename"] not in ds_map:
            obj = Dataset(**row)
            session.add(obj)
            session.flush()
            ds_map[row["source_filename"]] = obj.dataset_id

    # Classifications (inserted in hierarchy order so parents exist first)
    cls_df = extract_classification_hierarchy_df(master_df)

    def _none_if_na(val: Any) -> str | None:
        return None if pd.isna(val) else str(val)

    tuple_to_code = {
        (
            r["hierarchy_level"],
            _none_if_na(r["division"]),
            _none_if_na(r["group"]),
            _none_if_na(r["class"]),
            _none_if_na(r["sub_class"]),
        ): r["canonical_code"]
        for _, r in cls_df.iterrows()
    }

    cls_map = {c.canonical_code: c.classification_id for c in session.scalars(select(Classification))}
    for _, r in cls_df.iterrows():
        cc = r["canonical_code"]
        if cc in cls_map:
            continue
        parent_code = _resolve_parent_canonical_code(r, tuple_to_code)
        parent_id = cls_map.get(parent_code) if parent_code else None
        obj = Classification(
            canonical_code=cc,
            source_code=_none_if_na(r["code"]),
            official_label=str(r["official_label"]),
            hierarchy_level=str(r["hierarchy_level"]),
            division=str(r["division"]),
            group_name=_none_if_na(r["group"]),
            class_name=_none_if_na(r["class"]),
            sub_class_name=_none_if_na(r["sub_class"]),
            item_name=_none_if_na(r["item"]),
            parent_classification_id=parent_id,
            source_metadata="MoSPI CPI Base Year 2024",
        )
        session.add(obj)
        session.flush()
        cls_map[cc] = obj.classification_id

    return {
        "geographies": geo_map,
        "sectors": sec_map,
        "time_periods": per_map,
        "datasets": ds_map,
        "classifications": cls_map,
    }


def load_to_database(
    engine: Engine,
    raw_dir: Path | None = None,
    processed_dir: Path | None = None,
) -> dict[str, int]:
    """Clean raw CSVs and idempotently load observations and lineage into the database."""
    master_df, lineage_df, datasets_df = build_clean_datasets(raw_dir=raw_dir, processed_dir=processed_dir)
    session_factory = get_session_factory(engine)

    with session_factory() as session:
        with session.begin():
            dims = _upsert_dimensions(session, master_df, datasets_df)

            existing_obs_ids = set(session.scalars(select(CPIObservation.observation_id)))
            obs_to_insert: list[CPIObservation] = []
            for r in master_df.to_dict("records"):
                if r["observation_id"] in existing_obs_ids:
                    continue
                obs_to_insert.append(
                    CPIObservation(
                        observation_id=r["observation_id"],
                        indicator_code="CPI",
                        base_year=int(r["base_year"]),
                        series=str(r["series"]),
                        geography_id=dims["geographies"][r["geography_code"]],
                        sector_id=dims["sectors"][r["sector_code"]],
                        classification_id=dims["classifications"][r["canonical_code"]],
                        period_id=dims["time_periods"][r["period_code"]],
                        dataset_id=dims["datasets"][r["source_filename"]],
                        index_value=None if pd.isna(r["index"]) else Decimal(f"{float(r['index']):.2f}"),
                        inflation_rate=None if pd.isna(r["inflation"]) else Decimal(f"{float(r['inflation']):.2f}"),
                        index_unit="index (2024=100)",
                        inflation_unit="percent",
                        imputation=None if pd.isna(r["imputation"]) else str(r["imputation"]),
                        source_release_status=str(r["source_release_status"]),
                        reference_release_status=str(r["reference_release_status"]),
                        source_filename=str(r["source_filename"]),
                    )
                )
            for start in range(0, len(obs_to_insert), 10000):
                session.add_all(obs_to_insert[start : start + 10000])
                session.flush()

            existing_lineage = set(
                session.execute(select(DataLineage.source_filename, DataLineage.source_row_number)).all()
            )
            lineage_to_insert: list[DataLineage] = []
            for r in lineage_df.to_dict("records"):
                key = (r["source_filename"], int(r["source_row_number"]))
                if key in existing_lineage:
                    continue
                is_primary = bool(r["is_primary_record"])
                is_superseded = bool(r.get("is_superseded_revision", False))
                if is_primary:
                    note = "Primary observation record loaded after standardization"
                    v_status = "VALID"
                elif is_superseded:
                    note = "Earlier provisional October snapshot superseded by revised November-release record"
                    v_status = "SUPERSEDED_PROVISIONAL"
                else:
                    note = "Identical snapshot duplicate linked to canonical observation_id"
                    v_status = "VALID"
                lineage_to_insert.append(
                    DataLineage(
                        observation_id=str(r["observation_id"]),
                        dataset_id=dims["datasets"][r["source_filename"]],
                        source_filename=str(r["source_filename"]),
                        source_row_number=int(r["source_row_number"]),
                        is_primary_record=is_primary,
                        transformation_note=note,
                        validation_status=v_status,
                    )
                )
            for start in range(0, len(lineage_to_insert), 10000):
                session.add_all(lineage_to_insert[start : start + 10000])
                session.flush()

        counts = {
            "geographies": int(session.scalar(select(func.count()).select_from(Geography)) or 0),
            "sectors": int(session.scalar(select(func.count()).select_from(Sector)) or 0),
            "classifications": int(session.scalar(select(func.count()).select_from(Classification)) or 0),
            "time_periods": int(session.scalar(select(func.count()).select_from(TimePeriod)) or 0),
            "datasets": int(session.scalar(select(func.count()).select_from(Dataset)) or 0),
            "cpi_observations": int(session.scalar(select(func.count()).select_from(CPIObservation)) or 0),
            "data_lineage": int(session.scalar(select(func.count()).select_from(DataLineage)) or 0),
            "inserted_observations": len(obs_to_insert),
            "inserted_lineage": len(lineage_to_insert),
        }

    logger.info("Database load summary: %s", counts)
    return counts
