"""Clean, standardize, and consolidate raw CPI CSV files into a master dataset."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import pandas as pd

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

STRING_COLUMNS = [
    "series",
    "month",
    "state",
    "sector",
    "division",
    "group",
    "class",
    "sub_class",
    "item",
    "code",
    "imputation",
]

BUSINESS_KEY_COLS = [
    "base_year",
    "series",
    "year",
    "month_num",
    "state",
    "sector",
    "division",
    "group",
    "class",
    "sub_class",
    "item",
    "code",
]

OUTPUT_COLUMNS = [
    "base_year",
    "series",
    "year",
    "month_num",
    "month",
    "period_date",
    "state",
    "sector",
    "hierarchy_level",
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


def resolve_project_root() -> Path:
    """Return the CPI-Intelligence project root directory."""
    if Path("data/raw/cpi").exists():
        return Path(".")
    return Path(__file__).resolve().parent.parent


def determine_hierarchy_level(df: pd.DataFrame) -> pd.Series:
    """Classify each CPI row into its COICOP reporting level to avoid double-counting."""
    level = pd.Series("headline", index=df.index, dtype="string")
    level = level.mask(df["division"] == "Food and beverages", "division")
    level = level.mask(df["group"].notna(), "group")
    level = level.mask(df["class"].notna(), "class")
    level = level.mask(df["sub_class"].notna(), "sub_class")
    level = level.mask(df["item"].notna(), "item")
    return level


def clean_and_consolidate(raw_dir: Path, output_path: Path) -> pd.DataFrame:
    """Load all raw CPI CSVs, standardize fields, deduplicate overlaps, and write master CSV."""
    csv_files = sorted(raw_dir.glob("*.csv"))
    if not csv_files:
        raise FileNotFoundError(f"No CSV files found in {raw_dir}")

    frames = [pd.read_csv(f, dtype={"code": "string"}) for f in csv_files]
    df = pd.concat(frames, ignore_index=True)
    raw_count = len(df)

    for col in STRING_COLUMNS:
        series = df[col].astype("string").str.strip()
        df[col] = series.replace("", pd.NA)

    df["base_year"] = df["base_year"].astype("int64")
    df["year"] = df["year"].astype("int64")
    df["index"] = df["index"].astype("float64")
    df["inflation"] = df["inflation"].astype("float64")

    df["month_num"] = df["month"].map(MONTH_TO_NUM)
    if df["month_num"].isna().any():
        bad = df.loc[df["month_num"].isna(), "month"].unique().tolist()
        raise ValueError(f"Unrecognized month values: {bad}")
    df["month_num"] = df["month_num"].astype("int64")

    df["period_date"] = pd.to_datetime(
        df["year"].astype(str) + "-" + df["month_num"].astype(str).str.zfill(2) + "-01"
    ).dt.strftime("%Y-%m-%d")

    df["hierarchy_level"] = determine_hierarchy_level(df)

    # Guard against conflicting values before deduplicating overlapping snapshots.
    dup_mask = df.duplicated(subset=BUSINESS_KEY_COLS, keep=False)
    if dup_mask.any():
        conflicts = (
            df.loc[dup_mask]
            .groupby(BUSINESS_KEY_COLS, dropna=False)[["index", "inflation"]]
            .nunique()
        )
        bad_conflicts = conflicts[(conflicts["index"] > 1) | (conflicts["inflation"] > 1)]
        if not bad_conflicts.empty:
            raise ValueError(
                f"Cannot deduplicate: {len(bad_conflicts)} keys have conflicting index/inflation values"
            )

    df = df.drop_duplicates(subset=BUSINESS_KEY_COLS, keep="first").copy()

    df = df[OUTPUT_COLUMNS].sort_values(
        by=["year", "month_num", "state", "sector", "division", "code", "hierarchy_level"],
        na_position="first",
        kind="mergesort",
    ).reset_index(drop=True)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False)

    print(f"Loaded {raw_count} rows from {len(csv_files)} files")
    print(f"Removed {raw_count - len(df)} exact overlapping rows")
    print(f"Saved {len(df)} unique consolidated rows to {output_path}")
    return df


def main() -> int:
    """CLI entry point for CPI cleaning and consolidation."""
    root = resolve_project_root()
    parser = argparse.ArgumentParser(description="Clean and consolidate CPI CSV datasets.")
    parser.add_argument("--raw-dir", type=Path, default=root / "data" / "raw" / "cpi")
    parser.add_argument("--output", type=Path, default=root / "data" / "processed" / "cpi_master.csv")
    args = parser.parse_args()

    clean_and_consolidate(args.raw_dir, args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
