"""Evaluation suite: semantic resolution, hierarchy traversal, and Neo4j fallback."""

from __future__ import annotations

from backend.graph import create_neo4j_driver
from backend.semantic import SemanticQueryInput, SemanticResolver


def test_semantic_resolution_and_hierarchy_traversal(eval_runner, eval_engine) -> None:
    """Verify canonical resolution, COICOP hierarchy traversal, and Case F Neo4j fallback."""
    # Primary resolver (live Neo4j if available, else ontology fallback)
    ctx = eval_runner.resolver.resolve(
        SemanticQueryInput(
            geography_term="TN",
            sector_term="Combined",
            category_term="Food and beverages",
            measure_term="inflation",
            period_term="October 2026",
        )
    )
    assert ctx.semantic_status == "RESOLVED"
    assert ctx.geography_id == "TAMIL_NADU"
    assert ctx.classification_id == "01"
    assert len(ctx.hierarchy_children) == 3

    # Case F: Explicit Neo4j failure discloses limitation and falls back safely
    bad_driver = create_neo4j_driver(uri="bolt://127.0.0.1:17687", user="neo4j", password="bad")
    try:
        fallback_resolver = SemanticResolver(driver=bad_driver, pg_engine=eval_engine)
        fb_ctx = fallback_resolver.resolve(
            SemanticQueryInput(
                geography_term="All India",
                sector_term="Combined",
                category_term="pulses",
                measure_term="index",
                period_term="2026-10",
            )
        )
        assert fb_ctx.semantic_status == "RESOLVED"
        assert fb_ctx.backend_used == "ontology_postgres_fallback"
        assert fb_ctx.graph_available is False
        assert any("Neo4j" in w for w in fb_ctx.warnings)
        assert [a["canonical_code"] for a in fb_ctx.hierarchy_ancestors] == ["01", "01.1", "01.1.7"]
    finally:
        bad_driver.close()
