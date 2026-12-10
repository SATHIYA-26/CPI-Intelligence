"""PostgreSQL / SQLAlchemy ORM models, engine management, and session helpers."""

from __future__ import annotations

from collections.abc import Generator
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    text,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker

from backend.config import get_settings


class Base(DeclarativeBase):
    """Base declarative class for all CPI relational models."""


class Geography(Base):
    """Official geography entity (All India or individual state)."""

    __tablename__ = "geographies"

    geography_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    geography_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    official_name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    geography_type: Mapped[str] = mapped_column(String(32), nullable=False)  # country | state

    observations: Mapped[list["CPIObservation"]] = relationship(back_populates="geography")


class Sector(Base):
    """CPI population sector (Combined, Rural, Urban)."""

    __tablename__ = "sectors"

    sector_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sector_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    official_name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)

    observations: Mapped[list["CPIObservation"]] = relationship(back_populates="sector")


class Classification(Base):
    """Official CPI / COICOP classification hierarchy node."""

    __tablename__ = "classifications"

    classification_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    canonical_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    source_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    official_label: Mapped[str] = mapped_column(String(256), nullable=False)
    hierarchy_level: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    division: Mapped[str] = mapped_column(String(128), nullable=False)
    group_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    class_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    sub_class_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    item_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    parent_classification_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("classifications.classification_id"), nullable=True, index=True
    )
    source_metadata: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    parent: Mapped[Optional["Classification"]] = relationship(
        remote_side=[classification_id], back_populates="children"
    )
    children: Mapped[list["Classification"]] = relationship(back_populates="parent")
    observations: Mapped[list["CPIObservation"]] = relationship(back_populates="classification")


class TimePeriod(Base):
    """Monthly CPI reference period."""

    __tablename__ = "time_periods"
    __table_args__ = (UniqueConstraint("year", "month_num", name="uq_time_periods_year_month"),)

    period_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    period_code: Mapped[str] = mapped_column(String(16), unique=True, nullable=False, index=True)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    month_num: Mapped[int] = mapped_column(Integer, nullable=False)
    month_name: Mapped[str] = mapped_column(String(32), nullable=False)
    period_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)

    observations: Mapped[list["CPIObservation"]] = relationship(back_populates="period")


class Dataset(Base):
    """MoSPI source CSV dataset metadata."""

    __tablename__ = "datasets"

    dataset_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dataset_code: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    dataset_name: Mapped[str] = mapped_column(String(256), nullable=False)
    source_filename: Mapped[str] = mapped_column(String(256), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    base_year: Mapped[int] = mapped_column(Integer, nullable=False)
    series: Mapped[str] = mapped_column(String(32), nullable=False)
    publisher: Mapped[str] = mapped_column(String(128), nullable=False, default="MoSPI eSankhyiki")
    row_count: Mapped[int] = mapped_column(Integer, nullable=False)
    release_metadata: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    observations: Mapped[list["CPIObservation"]] = relationship(back_populates="dataset")
    lineage_records: Mapped[list["DataLineage"]] = relationship(back_populates="dataset")


class CPIObservation(Base):
    """Validated numerical CPI observation — PostgreSQL source of truth."""

    __tablename__ = "cpi_observations"
    __table_args__ = (
        UniqueConstraint(
            "base_year",
            "series",
            "geography_id",
            "sector_id",
            "classification_id",
            "period_id",
            name="uq_cpi_observation_business_key",
        ),
        Index("ix_cpi_obs_geo_sector_period", "geography_id", "sector_id", "period_id"),
        Index("ix_cpi_obs_cls_period", "classification_id", "period_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    observation_id: Mapped[str] = mapped_column(String(192), unique=True, nullable=False, index=True)
    indicator_code: Mapped[str] = mapped_column(String(32), nullable=False, default="CPI", index=True)
    base_year: Mapped[int] = mapped_column(Integer, nullable=False)
    series: Mapped[str] = mapped_column(String(32), nullable=False)

    geography_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("geographies.geography_id"), nullable=False
    )
    sector_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sectors.sector_id"), nullable=False
    )
    classification_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("classifications.classification_id"), nullable=False
    )
    period_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("time_periods.period_id"), nullable=False
    )
    dataset_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("datasets.dataset_id"), nullable=False
    )

    index_value: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 2), nullable=True)
    inflation_rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 2), nullable=True)
    index_unit: Mapped[str] = mapped_column(String(64), nullable=False, default="index (2024=100)")
    inflation_unit: Mapped[str] = mapped_column(String(32), nullable=False, default="percent")
    imputation: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    source_release_status: Mapped[str] = mapped_column(String(32), nullable=False, default="unknown")
    reference_release_status: Mapped[str] = mapped_column(String(32), nullable=False, default="unknown")
    source_filename: Mapped[str] = mapped_column(String(256), nullable=False)

    geography: Mapped[Geography] = relationship(back_populates="observations")
    sector: Mapped[Sector] = relationship(back_populates="observations")
    classification: Mapped[Classification] = relationship(back_populates="observations")
    period: Mapped[TimePeriod] = relationship(back_populates="observations")
    dataset: Mapped[Dataset] = relationship(back_populates="observations")
    lineage_records: Mapped[list["DataLineage"]] = relationship(back_populates="observation")


class DataLineage(Base):
    """Source-to-observation lineage tracking every raw CSV row."""

    __tablename__ = "data_lineage"
    __table_args__ = (
        UniqueConstraint("source_filename", "source_row_number", name="uq_lineage_source_row"),
    )

    lineage_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    observation_id: Mapped[str] = mapped_column(
        String(192), ForeignKey("cpi_observations.observation_id"), nullable=False, index=True
    )
    dataset_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("datasets.dataset_id"), nullable=False
    )
    source_filename: Mapped[str] = mapped_column(String(256), nullable=False)
    source_row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    is_primary_record: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    transformation_note: Mapped[str] = mapped_column(Text, nullable=False)
    validation_status: Mapped[str] = mapped_column(String(32), nullable=False, default="VALID")
    loaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    observation: Mapped[CPIObservation] = relationship(back_populates="lineage_records")
    dataset: Mapped[Dataset] = relationship(back_populates="lineage_records")


def create_engine_from_url(database_url: str | None = None) -> Engine:
    """Create a SQLAlchemy engine with SQLite FK support when testing locally."""
    url = database_url or get_settings().active_database_url
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    engine = create_engine(url, pool_pre_ping=True, connect_args=connect_args)

    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _connection_record) -> None:
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


def get_session_factory(engine: Engine | None = None) -> sessionmaker[Session]:
    """Return a configured SQLAlchemy session factory."""
    bound_engine = engine or create_engine_from_url()
    return sessionmaker(bind=bound_engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db_session(engine: Engine | None = None) -> Generator[Session, None, None]:
    """Yield a transactional database session and ensure closure."""
    session_local = get_session_factory(engine)
    session = session_local()
    try:
        yield session
    finally:
        session.close()


def init_db(engine: Engine | None = None) -> Engine:
    """Create all schema tables directly (primarily for isolated test databases)."""
    bound_engine = engine or create_engine_from_url()
    Base.metadata.create_all(bind=bound_engine)
    return bound_engine


def check_db_connection(engine: Engine | None = None) -> tuple[bool, str]:
    """Verify database connectivity without exposing credentials."""
    bound_engine = engine or create_engine_from_url()
    try:
        with bound_engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True, "ok"
    except Exception as exc:
        return False, type(exc).__name__
