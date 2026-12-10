"""Initial CPI relational schema with dimensions, observations, and lineage.

Revision ID: 001_initial_cpi_schema
Revises:
Create Date: 2026-12-10
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "001_initial_cpi_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create core CPI tables, foreign keys, unique constraints, and indexes."""
    op.create_table(
        "geographies",
        sa.Column("geography_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("geography_code", sa.String(length=64), nullable=False),
        sa.Column("official_name", sa.String(length=128), nullable=False),
        sa.Column("geography_type", sa.String(length=32), nullable=False),
        sa.PrimaryKeyConstraint("geography_id"),
        sa.UniqueConstraint("official_name"),
    )
    op.create_index("ix_geographies_geography_code", "geographies", ["geography_code"], unique=True)

    op.create_table(
        "sectors",
        sa.Column("sector_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("sector_code", sa.String(length=32), nullable=False),
        sa.Column("official_name", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("sector_id"),
        sa.UniqueConstraint("official_name"),
    )
    op.create_index("ix_sectors_sector_code", "sectors", ["sector_code"], unique=True)

    op.create_table(
        "classifications",
        sa.Column("classification_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("canonical_code", sa.String(length=64), nullable=False),
        sa.Column("source_code", sa.String(length=64), nullable=True),
        sa.Column("official_label", sa.String(length=256), nullable=False),
        sa.Column("hierarchy_level", sa.String(length=32), nullable=False),
        sa.Column("division", sa.String(length=128), nullable=False),
        sa.Column("group_name", sa.String(length=128), nullable=True),
        sa.Column("class_name", sa.String(length=256), nullable=True),
        sa.Column("sub_class_name", sa.String(length=256), nullable=True),
        sa.Column("item_name", sa.String(length=256), nullable=True),
        sa.Column("parent_classification_id", sa.Integer(), nullable=True),
        sa.Column("source_metadata", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["parent_classification_id"], ["classifications.classification_id"]),
        sa.PrimaryKeyConstraint("classification_id"),
    )
    op.create_index("ix_classifications_canonical_code", "classifications", ["canonical_code"], unique=True)
    op.create_index("ix_classifications_hierarchy_level", "classifications", ["hierarchy_level"], unique=False)
    op.create_index("ix_classifications_parent_classification_id", "classifications", ["parent_classification_id"], unique=False)

    op.create_table(
        "time_periods",
        sa.Column("period_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("period_code", sa.String(length=16), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("month_num", sa.Integer(), nullable=False),
        sa.Column("month_name", sa.String(length=32), nullable=False),
        sa.Column("period_date", sa.Date(), nullable=False),
        sa.PrimaryKeyConstraint("period_id"),
        sa.UniqueConstraint("year", "month_num", name="uq_time_periods_year_month"),
    )
    op.create_index("ix_time_periods_period_code", "time_periods", ["period_code"], unique=True)
    op.create_index("ix_time_periods_period_date", "time_periods", ["period_date"], unique=False)

    op.create_table(
        "datasets",
        sa.Column("dataset_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("dataset_code", sa.String(length=128), nullable=False),
        sa.Column("dataset_name", sa.String(length=256), nullable=False),
        sa.Column("source_filename", sa.String(length=256), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("base_year", sa.Integer(), nullable=False),
        sa.Column("series", sa.String(length=32), nullable=False),
        sa.Column("publisher", sa.String(length=128), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("release_metadata", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("dataset_id"),
        sa.UniqueConstraint("dataset_code"),
        sa.UniqueConstraint("source_filename"),
    )

    op.create_table(
        "cpi_observations",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("observation_id", sa.String(length=192), nullable=False),
        sa.Column("indicator_code", sa.String(length=32), nullable=False),
        sa.Column("base_year", sa.Integer(), nullable=False),
        sa.Column("series", sa.String(length=32), nullable=False),
        sa.Column("geography_id", sa.Integer(), nullable=False),
        sa.Column("sector_id", sa.Integer(), nullable=False),
        sa.Column("classification_id", sa.Integer(), nullable=False),
        sa.Column("period_id", sa.Integer(), nullable=False),
        sa.Column("dataset_id", sa.Integer(), nullable=False),
        sa.Column("index_value", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("inflation_rate", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("index_unit", sa.String(length=64), nullable=False),
        sa.Column("inflation_unit", sa.String(length=32), nullable=False),
        sa.Column("imputation", sa.String(length=16), nullable=True),
        sa.Column("source_release_status", sa.String(length=32), nullable=False),
        sa.Column("reference_release_status", sa.String(length=32), nullable=False),
        sa.Column("source_filename", sa.String(length=256), nullable=False),
        sa.ForeignKeyConstraint(["classification_id"], ["classifications.classification_id"]),
        sa.ForeignKeyConstraint(["dataset_id"], ["datasets.dataset_id"]),
        sa.ForeignKeyConstraint(["geography_id"], ["geographies.geography_id"]),
        sa.ForeignKeyConstraint(["period_id"], ["time_periods.period_id"]),
        sa.ForeignKeyConstraint(["sector_id"], ["sectors.sector_id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "base_year",
            "series",
            "geography_id",
            "sector_id",
            "classification_id",
            "period_id",
            name="uq_cpi_observation_business_key",
        ),
    )
    op.create_index("ix_cpi_observations_observation_id", "cpi_observations", ["observation_id"], unique=True)
    op.create_index("ix_cpi_observations_indicator_code", "cpi_observations", ["indicator_code"], unique=False)
    op.create_index("ix_cpi_obs_geo_sector_period", "cpi_observations", ["geography_id", "sector_id", "period_id"], unique=False)
    op.create_index("ix_cpi_obs_cls_period", "cpi_observations", ["classification_id", "period_id"], unique=False)

    op.create_table(
        "data_lineage",
        sa.Column("lineage_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("observation_id", sa.String(length=192), nullable=False),
        sa.Column("dataset_id", sa.Integer(), nullable=False),
        sa.Column("source_filename", sa.String(length=256), nullable=False),
        sa.Column("source_row_number", sa.Integer(), nullable=False),
        sa.Column("is_primary_record", sa.Boolean(), nullable=False),
        sa.Column("transformation_note", sa.Text(), nullable=False),
        sa.Column("validation_status", sa.String(length=32), nullable=False),
        sa.Column("loaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["dataset_id"], ["datasets.dataset_id"]),
        sa.ForeignKeyConstraint(["observation_id"], ["cpi_observations.observation_id"]),
        sa.PrimaryKeyConstraint("lineage_id"),
        sa.UniqueConstraint("source_filename", "source_row_number", name="uq_lineage_source_row"),
    )
    op.create_index("ix_data_lineage_observation_id", "data_lineage", ["observation_id"], unique=False)


def downgrade() -> None:
    """Drop all CPI tables."""
    op.drop_index("ix_data_lineage_observation_id", table_name="data_lineage")
    op.drop_table("data_lineage")
    op.drop_index("ix_cpi_obs_cls_period", table_name="cpi_observations")
    op.drop_index("ix_cpi_obs_geo_sector_period", table_name="cpi_observations")
    op.drop_index("ix_cpi_observations_indicator_code", table_name="cpi_observations")
    op.drop_index("ix_cpi_observations_observation_id", table_name="cpi_observations")
    op.drop_table("cpi_observations")
    op.drop_table("datasets")
    op.drop_index("ix_time_periods_period_date", table_name="time_periods")
    op.drop_index("ix_time_periods_period_code", table_name="time_periods")
    op.drop_table("time_periods")
    op.drop_index("ix_classifications_parent_classification_id", table_name="classifications")
    op.drop_index("ix_classifications_hierarchy_level", table_name="classifications")
    op.drop_index("ix_classifications_canonical_code", table_name="classifications")
    op.drop_table("classifications")
    op.drop_index("ix_sectors_sector_code", table_name="sectors")
    op.drop_table("sectors")
    op.drop_index("ix_geographies_geography_code", table_name="geographies")
    op.drop_table("geographies")
