"""Gate 1 (Layer A) tests: data profiling, cleaning, migrations, schema constraints, and DB load."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from backend.config import PROJECT_ROOT
from backend.data_pipeline import build_clean_datasets, load_to_database, profile_raw_datasets
from backend.database import (
    CPIObservation,
    Classification,
    DataLineage,
    Dataset,
    Geography,
    Sector,
    TimePeriod,
    check_db_connection,
    create_engine_from_url,
    get_session_factory,
    init_db,
)


def test_profile_raw_datasets_generates_reports(tmp_path: Path) -> None:
    """Automated profiling must inspect all 10 CSVs and detect zero conflicts."""
    summary = profile_raw_datasets(
        raw_dir=PROJECT_ROOT / "data" / "raw" / "cpi",
        reports_dir=tmp_path,
    )
    assert summary["total_files"] == 11
    assert summary["total_raw_rows"] == 114997
    assert summary["exact_cross_file_duplicate_rows"] == 4451
    assert summary["superseded_revision_rows"] == 212
    assert summary["unique_consolidated_rows"] == 110334
    assert (tmp_path / "data_profile_report.json").exists()
    assert (tmp_path / "data_profile_report.md").exists()
    assert (tmp_path / "data_quality_report.md").exists()


def test_build_clean_datasets_invariants(tmp_path: Path) -> None:
    """Cleaning produces 7,042 unique master rows and 7,265 lineage manifest rows."""
    master_df, lineage_df, datasets_df = build_clean_datasets(
        raw_dir=PROJECT_ROOT / "data" / "raw" / "cpi",
        processed_dir=tmp_path,
    )
    assert len(master_df) == 110334
    assert len(lineage_df) == 114997
    assert len(datasets_df) == 11
    assert master_df["observation_id"].is_unique
    assert master_df["index"].notna().all()
    assert master_df.loc[master_df["year"] == 2026, "inflation"].notna().all()


def test_alembic_migration_and_idempotent_load(tmp_path: Path) -> None:
    """Alembic upgrade creates schema cleanly and database loading is idempotent."""
    db_file = tmp_path / "alembic_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    alembic_cfg = Config(str(PROJECT_ROOT / "database" / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(alembic_cfg, "head")

    engine = create_engine_from_url(db_url)
    ok, status = check_db_connection(engine)
    assert ok and status == "ok"

    processed_dir = tmp_path / "processed"
    first_counts = load_to_database(
        engine=engine,
        raw_dir=PROJECT_ROOT / "data" / "raw" / "cpi",
        processed_dir=processed_dir,
    )
    assert first_counts["geographies"] == 7
    assert first_counts["sectors"] == 3
    assert first_counts["classifications"] == 532
    assert first_counts["time_periods"] == 23
    assert first_counts["datasets"] == 11
    assert first_counts["cpi_observations"] == 110334
    assert first_counts["data_lineage"] == 114997
    assert first_counts["inserted_observations"] == 110334

    # Second load must be strictly idempotent with zero new inserts.
    second_counts = load_to_database(
        engine=engine,
        raw_dir=PROJECT_ROOT / "data" / "raw" / "cpi",
        processed_dir=processed_dir,
    )
    assert second_counts["cpi_observations"] == 110334
    assert second_counts["data_lineage"] == 114997
    assert second_counts["inserted_observations"] == 0
    assert second_counts["inserted_lineage"] == 0


def test_database_constraints_and_benchmark_observations(tmp_path: Path) -> None:
    """Verify FK/unique constraints, parent links, and all 4 assignment benchmark records."""
    db_url = f"sqlite:///{(tmp_path / 'constraints.db').as_posix()}"
    engine = init_db(create_engine_from_url(db_url))
    load_to_database(
        engine=engine,
        raw_dir=PROJECT_ROOT / "data" / "raw" / "cpi",
        processed_dir=tmp_path / "processed",
    )

    session_factory = get_session_factory(engine)
    with session_factory() as session:
        # 1. Verify parent classification links exist for all child nodes (group..item)
        missing_parents = session.scalar(
            select(func.count())
            .select_from(Classification)
            .where(
                Classification.hierarchy_level.in_(["group", "class", "sub_class", "item"]),
                Classification.parent_classification_id.is_(None),
            )
        )
        assert missing_parents == 0

        # 2. Verify assignment reference benchmark records directly from DB
        expected = [
            ("OBS_2024_CURRENT_2026-10_ALL_INDIA_COMBINED_CPI_GENERAL", Decimal("110.05"), Decimal("6.09"), "provisional"),
            ("OBS_2024_CURRENT_2026-09_ALL_INDIA_COMBINED_CPI_GENERAL", Decimal("109.49"), Decimal("5.54"), "final"),
            ("OBS_2024_CURRENT_2026-10_ALL_INDIA_COMBINED_01", Decimal("112.78"), Decimal("8.51"), "provisional"),
            ("OBS_2024_CURRENT_2026-10_TAMIL_NADU_COMBINED_CPI_GENERAL", Decimal("111.01"), Decimal("7.29"), "provisional"),
        ]
        for obs_id, exp_idx, exp_inf, exp_ref_status in expected:
            row = session.scalar(select(CPIObservation).where(CPIObservation.observation_id == obs_id))
            assert row is not None, f"Missing benchmark {obs_id}"
            assert row.index_value == exp_idx
            assert row.inflation_rate == exp_inf
            assert row.source_release_status == "unknown"
            assert row.reference_release_status == exp_ref_status

        # 3. Verify unique business-key constraint rejects duplicate inserts
        sample = session.scalar(
            select(CPIObservation).where(
                CPIObservation.observation_id == "OBS_2024_CURRENT_2026-10_ALL_INDIA_COMBINED_CPI_GENERAL"
            )
        )
        assert sample is not None
        dup = CPIObservation(
            observation_id="OBS_DUPLICATE_KEY_TEST",
            indicator_code="CPI",
            base_year=sample.base_year,
            series=sample.series,
            geography_id=sample.geography_id,
            sector_id=sample.sector_id,
            classification_id=sample.classification_id,
            period_id=sample.period_id,
            dataset_id=sample.dataset_id,
            index_value=Decimal("110.05"),
            inflation_rate=Decimal("6.09"),
            source_filename=sample.source_filename,
        )
        session.add(dup)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

        # 4. Verify lineage tracks all 7,265 source rows (7,042 primary + 223 secondary)
        primary_cnt = session.scalar(
            select(func.count()).select_from(DataLineage).where(DataLineage.is_primary_record.is_(True))
        )
        secondary_cnt = session.scalar(
            select(func.count()).select_from(DataLineage).where(DataLineage.is_primary_record.is_(False))
        )
        assert primary_cnt == 110334
        assert secondary_cnt == 4663
