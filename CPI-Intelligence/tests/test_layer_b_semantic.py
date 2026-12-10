"""Gate 4 (Layer B) tests: semantic resolution, ambiguity detection, hierarchy, and Neo4j fallback."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.config import PROJECT_ROOT
from backend.data_pipeline import load_to_database
from backend.database import check_db_connection, create_engine_from_url, init_db
from backend.graph import check_neo4j_connection, create_neo4j_driver
from backend.semantic import SemanticQueryInput, SemanticResolver


def test_exact_and_alias_resolution_without_graph(tmp_path: Path) -> None:
    """Deterministic ontology + PostgreSQL fallback resolves aliases and discloses Neo4j unavailability."""
    db_url = f"sqlite:///{(tmp_path / 'semantic.db').as_posix()}"
    pg_engine = init_db(create_engine_from_url(db_url))
    load_to_database(
        engine=pg_engine,
        raw_dir=PROJECT_ROOT / "data" / "raw" / "cpi",
        processed_dir=tmp_path / "processed",
    )

    unreachable_driver = create_neo4j_driver(uri="bolt://127.0.0.1:17687", user="neo4j", password="bad")
    try:
        resolver = SemanticResolver(driver=unreachable_driver, pg_engine=pg_engine)
        ctx = resolver.resolve(
            SemanticQueryInput(
                geography_term="TN",
                sector_term="Combined",
                category_term="headline cpi",
                measure_term="cpi inflation",
                period_term="October 2026",
            )
        )
        assert ctx.semantic_status == "RESOLVED"
        assert ctx.backend_used == "ontology_postgres_fallback"
        assert ctx.graph_available is False
        assert any("Neo4j knowledge graph is unavailable" in w for w in ctx.warnings)
        assert ctx.geography_id == "TAMIL_NADU"
        assert ctx.sector_id == "COMBINED"
        assert ctx.classification_id == "CPI_GENERAL"
        assert ctx.measure_id == "INFLATION_RATE"
        assert ctx.measure_unit == "percent"
        assert ctx.period_id == "2026-10"
        assert set(ctx.resolved_aliases) == {"TN", "cpi inflation", "headline cpi"}
        assert ctx.relevant_observation_ids == ["OBS_2024_CURRENT_2026-10_TAMIL_NADU_COMBINED_CPI_GENERAL"]
    finally:
        unreachable_driver.close()


def test_ambiguity_detection_never_collapses_silently() -> None:
    """Ambiguous phrases like 'food inflation', 'cpi value', and 'Eggs' must trigger clarification."""
    resolver = SemanticResolver()

    # 1. Ambiguous classification ('food inflation' -> 01 vs 01.1, while implying INFLATION_RATE)
    ctx_food = resolver.resolve(
        SemanticQueryInput(
            geography_term="Tamil Nadu",
            category_term="food inflation",
            period_term="October 2026",
        )
    )
    assert ctx_food.semantic_status == "AMBIGUOUS_CONCEPT"
    assert ctx_food.classification_id is None
    assert ctx_food.measure_id == "INFLATION_RATE"
    assert {c["canonical_code"] for c in ctx_food.classification_candidates} == {"01", "01.1"}
    assert len(ctx_food.clarification_prompts) >= 1

    # 2. Ambiguous measure ('cpi value' -> INDEX_VALUE vs INFLATION_RATE)
    ctx_val = resolver.resolve(
        SemanticQueryInput(
            geography_term="All India",
            sector_term="Combined",
            category_term="CPI (General)",
            measure_term="cpi value",
            period_term="2026-10",
        )
    )
    assert ctx_val.semantic_status == "AMBIGUOUS_CONCEPT"
    assert ctx_val.measure_id is None
    assert set(ctx_val.measure_candidates) == {"INDEX_VALUE", "INFLATION_RATE"}

    # 3. Duplicate label across COICOP sub_class vs item ('Eggs')
    ctx_eggs = resolver.resolve(
        SemanticQueryInput(
            geography_term="All India",
            sector_term="Combined",
            category_term="Eggs",
            measure_term="inflation",
            period_term="2026-10",
        )
    )
    assert ctx_eggs.semantic_status == "AMBIGUOUS_CONCEPT"
    assert {c["canonical_code"] for c in ctx_eggs.classification_candidates} == {"01.1.4.8", "01.1.4.8.1.01"}


def test_sector_ambiguity_and_unsupported_concepts(tmp_path: Path) -> None:
    """Omitted sector with multiple candidates flags ambiguity; unsupported concepts fail safely."""
    db_url = f"sqlite:///{(tmp_path / 'sector_test.db').as_posix()}"
    pg_engine = init_db(create_engine_from_url(db_url))
    load_to_database(
        engine=pg_engine,
        raw_dir=PROJECT_ROOT / "data" / "raw" / "cpi",
        processed_dir=tmp_path / "processed",
    )
    resolver = SemanticResolver(pg_engine=pg_engine)

    # All India without sector has 3 valid sectors -> RESOLVED_WITH_AMBIGUITY
    ctx_sec = resolver.resolve(
        SemanticQueryInput(
            geography_term="All India",
            category_term="Food and beverages",
            measure_term="inflation",
            period_term="October 2026",
        )
    )
    assert ctx_sec.semantic_status == "RESOLVED_WITH_AMBIGUITY"
    assert ctx_sec.sector_id is None
    assert ctx_sec.sector_candidates == ["COMBINED", "RURAL", "URBAN"]

    # Unsupported category ('Fuel') and unsupported state ('Maharashtra')
    ctx_unsup = resolver.resolve(
        SemanticQueryInput(
            geography_term="Maharashtra",
            category_term="Fuel",
            measure_term="inflation",
            period_term="October 2026",
        )
    )
    assert ctx_unsup.semantic_status == "UNSUPPORTED_CONCEPT"
    assert ctx_unsup.classification_id is None
    assert ctx_unsup.geography_id is None
    assert set(ctx_unsup.unsupported_terms) == {"Maharashtra", "Fuel"}

    # Invalid period ('13/2026')
    ctx_bad_period = resolver.resolve(
        SemanticQueryInput(
            geography_term="All India",
            sector_term="Combined",
            category_term="General",
            measure_term="inflation",
            period_term="2026-13",
        )
    )
    assert ctx_bad_period.semantic_status == "UNSUPPORTED_CONCEPT"
    assert ctx_bad_period.period_id is None


def test_live_neo4j_semantic_resolution_and_hierarchy() -> None:
    """Verify live Neo4j-backed semantic resolution, hierarchy traversal, and observation pointers."""
    pg_engine = create_engine_from_url()
    pg_ok, _ = check_db_connection(pg_engine)
    neo_ok, _ = check_neo4j_connection()
    if not (pg_ok and neo_ok):
        pytest.skip("Live PostgreSQL/Neo4j not available for Gate 4 integration test.")

    driver = create_neo4j_driver()
    try:
        resolver = SemanticResolver(driver=driver, pg_engine=pg_engine)
        ctx = resolver.resolve(
            SemanticQueryInput(
                geography_term="All India",
                sector_term="Combined",
                category_term="pulses",
                measure_term="index value",
                period_term="Oct 2026",
            )
        )
        assert ctx.semantic_status == "RESOLVED"
        assert ctx.backend_used == "neo4j"
        assert ctx.graph_available is True
        assert ctx.classification_id == "01.1.7.6"
        assert [a["canonical_code"] for a in ctx.hierarchy_ancestors] == ["01", "01.1", "01.1.7"]
        assert len(ctx.hierarchy_children) >= 1
        assert ctx.relevant_observation_ids == ["OBS_2024_CURRENT_2026-10_ALL_INDIA_COMBINED_01.1.7.6"]
        assert len(ctx.relevant_postgres_ids) == 1
    finally:
        driver.close()
