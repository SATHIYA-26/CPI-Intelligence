"""Run Layer A data profiling, cleaning, schema initialization, and database loading."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.config import configure_logging, get_settings
from backend.data_pipeline import build_clean_datasets, load_to_database, profile_raw_datasets
from backend.database import check_db_connection, create_engine_from_url, init_db


def main() -> int:
    """CLI entry point for Layer A pipeline execution."""
    configure_logging()
    settings = get_settings()

    parser = argparse.ArgumentParser(description="Run Layer A profiling, cleaning, and DB load.")
    parser.add_argument("--profile-only", action="store_true", help="Run profiling and cleaning without DB load")
    parser.add_argument("--init-db", action="store_true", help="Create schema tables via SQLAlchemy before loading")
    parser.add_argument("--db-url", type=str, default=None, help="Optional database URL override")
    args = parser.parse_args()

    summary = profile_raw_datasets(settings.raw_data_dir, settings.reports_dir)
    print(f"Profiled {summary['total_files']} files ({summary['total_raw_rows']} raw rows, {summary['unique_consolidated_rows']} unique).")

    master_df, lineage_df, _ = build_clean_datasets(settings.raw_data_dir, settings.processed_data_dir)
    print(f"Prepared {len(master_df)} master rows and {len(lineage_df)} lineage rows in {settings.processed_data_dir}.")

    if args.profile_only:
        return 0

    engine = create_engine_from_url(args.db_url)
    ok, status = check_db_connection(engine)
    if not ok:
        print(f"ERROR: Database unavailable ({status}). Start PostgreSQL (or pass --db-url) and retry.")
        return 1

    if args.init_db:
        init_db(engine)

    counts = load_to_database(engine, settings.raw_data_dir, settings.processed_data_dir)
    print("Database load completed:", counts)
    return 0


if __name__ == "__main__":
    sys.exit(main())
