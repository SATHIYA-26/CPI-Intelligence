"""Validate raw CPI CSV datasets for schema, types, completeness, and consistency."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import pandas as pd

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

REQUIRED_NON_NULL = [
    "base_year",
    "series",
    "year",
    "month",
    "state",
    "sector",
    "division",
    "index",
    "inflation",
]

VALID_MONTHS = {
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
}

BUSINESS_KEY_COLS = [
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


def resolve_raw_dir() -> Path:
    """Return the raw CPI CSV directory regardless of current working directory."""
    cwd_path = Path("data/raw/cpi")
    if cwd_path.exists():
        return cwd_path
    return Path(__file__).resolve().parent.parent / "data" / "raw" / "cpi"


def validate_raw_files(raw_dir: Path) -> int:
    """Run validation checks across all raw CSV files and return an error count."""
    csv_files = sorted(raw_dir.glob("*.csv"))
    if not csv_files:
        print(f"ERROR: No CSV files found in {raw_dir}")
        return 1

    errors: list[str] = []
    warnings: list[str] = []
    frames: list[pd.DataFrame] = []

    print(f"Validating {len(csv_files)} CSV files in {raw_dir}...")
    for file_path in csv_files:
        df = pd.read_csv(file_path, dtype={"code": "string"})
        df["_source_file"] = file_path.name
        frames.append(df)

        if df.empty:
            errors.append(f"{file_path.name}: file is empty")
            continue

        actual_cols = [c for c in df.columns if c != "_source_file"]
        if actual_cols != EXPECTED_COLUMNS:
            errors.append(
                f"{file_path.name}: schema mismatch; expected {EXPECTED_COLUMNS}, got {actual_cols}"
            )
            continue

        for col in REQUIRED_NON_NULL:
            null_count = int(df[col].isna().sum())
            if null_count > 0:
                errors.append(f"{file_path.name}: {null_count} nulls in required column '{col}'")

        for num_col in ["base_year", "year", "index", "inflation"]:
            if not pd.api.types.is_numeric_dtype(df[num_col]):
                errors.append(f"{file_path.name}: '{num_col}' is not numeric ({df[num_col].dtype})")

        if (df["index"] <= 0).any():
            errors.append(f"{file_path.name}: non-positive values found in 'index'")

        bad_months = set(df["month"].dropna().unique()) - VALID_MONTHS
        if bad_months:
            errors.append(f"{file_path.name}: invalid month names {sorted(bad_months)}")

        intra_dups = int(df.drop(columns=["_source_file"]).duplicated().sum())
        if intra_dups > 0:
            errors.append(f"{file_path.name}: {intra_dups} intra-file duplicate rows")

        for col in ["series", "month", "state", "sector", "division", "group", "class", "sub_class", "item", "code"]:
            vals = df[col].dropna().astype(str)
            ws_count = int((vals != vals.str.strip()).sum())
            if ws_count > 0:
                warnings.append(f"{file_path.name}: {ws_count} values with extra whitespace in '{col}'")

    if frames:
        combined = pd.concat(frames, ignore_index=True)
        total_rows = len(combined)
        exact_dups = int(combined.drop(columns=["_source_file"]).duplicated().sum())

        dup_mask = combined.duplicated(subset=BUSINESS_KEY_COLS, keep=False)
        if dup_mask.any():
            grouped = combined.loc[dup_mask].groupby(BUSINESS_KEY_COLS, dropna=False)[["index", "inflation"]].nunique()
            conflicts = grouped[(grouped["index"] > 1) | (grouped["inflation"] > 1)]
            if not conflicts.empty:
                errors.append(
                    f"Cross-file conflict: {len(conflicts)} business keys have differing index/inflation values"
                )

        print(f"Total raw rows across files: {total_rows}")
        print(f"Cross-file exact duplicate rows (safe to deduplicate): {exact_dups}")
        print(f"Expected unique rows after consolidation: {total_rows - exact_dups}")
        print(f"States: {sorted(combined['state'].dropna().unique().tolist())}")
        print(f"Sectors: {sorted(combined['sector'].dropna().unique().tolist())}")
        print(f"Divisions: {sorted(combined['division'].dropna().unique().tolist())}")
        print(f"Years: {sorted(combined['year'].dropna().unique().tolist())}")
        print(f"Index range: {combined['index'].min()} to {combined['index'].max()}")
        print(f"Inflation range: {combined['inflation'].min()} to {combined['inflation'].max()}")

    if warnings:
        print("\nWarnings:")
        for w in warnings:
            print(f"  - {w}")

    if errors:
        print("\nValidation FAILED:")
        for err in errors:
            print(f"  - {err}")
        return len(errors)

    print("\nValidation PASSED: 0 errors found.")
    return 0


def main() -> int:
    """CLI entry point for raw CPI dataset validation."""
    parser = argparse.ArgumentParser(description="Validate raw CPI CSV datasets.")
    parser.add_argument("--raw-dir", type=Path, default=resolve_raw_dir(), help="Path to raw CSV folder")
    args = parser.parse_args()
    return validate_raw_files(args.raw_dir)


if __name__ == "__main__":
    sys.exit(main())
