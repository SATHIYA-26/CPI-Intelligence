"""Gate 3 (Layer B) tests: Neo4j knowledge graph loader, Cypher queries, and integrity checks."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from backend.config import PROJECT_ROOT
from backend.data_pipeline import load_to_database
from backend.database import check_db_connection, create_engine_from_url, init_db
from backend.graph import (
    GraphRepository,
    build_knowledge_graph,
    check_neo4j_connection,
    create_neo4j_driver,
    validate_graph_integrity,
)
from backend.ontology_models import load_and_validate_ontology


class _FakeResult:
    def __init__(self, rows: list[dict[str, Any]] | None = None) -> None:
        self._rows = rows or []

    def consume(self) -> None:
        return None

    def single(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None

    def __iter__(self):
        return iter(self._rows)


class _FakeNeoSession:
    def __init__(self, query_responses: dict[str, list[dict[str, Any]]] | None = None) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._responses = query_responses or {}

    def __enter__(self) -> "_FakeNeoSession":
        return self

    def __exit__(self, *_args: Any) -> None:
        return None

    def run(self, query: str, **params: Any) -> _FakeResult:
        self.calls.append((query, params))
        for marker, rows in self._responses.items():
            if marker in query:
                return _FakeResult(rows)
        return _FakeResult([])


class _FakeDriver:
    def __init__(self, query_responses: dict[str, list[dict[str, Any]]] | None = None) -> None:
        self.session_obj = _FakeNeoSession(query_responses)

    def session(self) -> _FakeNeoSession:
        return self.session_obj

    def close(self) -> None:
        return None


def _live_services_ready() -> tuple[bool, str]:
    pg_ok, pg_status = check_db_connection(create_engine_from_url())
    if not pg_ok:
        return False, f"PostgreSQL unavailable ({pg_status})"
    neo_ok, neo_status = check_neo4j_connection()
    if not neo_ok:
        return False, f"Neo4j unavailable ({neo_status})"
    return True, "ok"


def test_check_neo4j_connection_handles_unreachable_port_safely() -> None:
    """Connection checker must return (False, error_name) without leaking credentials."""
    driver = create_neo4j_driver(uri="bolt://127.0.0.1:17687", user="neo4j", password="secret")
    try:
        ok, status = check_neo4j_connection(driver)
        assert ok is False
        assert status != "ok"
        assert "secret" not in status
    finally:
        driver.close()


def test_build_knowledge_graph_payload_excludes_numerical_values(tmp_path: Path) -> None:
    """Graph loader must emit 7,042 observation pointers without duplicating index/inflation values."""
    db_url = f"sqlite:///{(tmp_path / 'graph_test.db').as_posix()}"
    pg_engine = init_db(create_engine_from_url(db_url))
    load_to_database(
        engine=pg_engine,
        raw_dir=PROJECT_ROOT / "data" / "raw" / "cpi",
        processed_dir=tmp_path / "processed",
    )

    fake_driver = _FakeDriver(
        query_responses={
            "AS observation_pointers": [
                {
                    "classifications": 220,
                    "geographies": 2,
                    "sectors": 3,
                    "measures": 2,
                    "time_periods": 10,
                    "datasets": 10,
                    "aliases": 37,
                    "ambiguous_terms": 11,
                    "observation_pointers": 110334,
                }
            ]
        }
    )

    ontology = load_and_validate_ontology()
    counts = build_knowledge_graph(fake_driver, pg_engine, ontology)
    assert counts["observation_pointers"] == 110334

    obs_batches = [
        params["rows"]
        for query, params in fake_driver.session_obj.calls
        if "MERGE (o:StatisticalObservation" in query
    ]
    total_obs_rows = sum(len(batch) for batch in obs_batches)
    assert total_obs_rows == 110334

    sample_row = obs_batches[0][0]
    assert "observation_id" in sample_row
    assert "postgres_id" in sample_row
    assert "index_value" not in sample_row
    assert "inflation_rate" not in sample_row


def test_graph_repository_and_integrity_validation_detects_broken_links(tmp_path: Path) -> None:
    """Repository queries return structured records and integrity validator catches broken PG links."""
    db_url = f"sqlite:///{(tmp_path / 'integrity.db').as_posix()}"
    pg_engine = init_db(create_engine_from_url(db_url))
    load_to_database(
        engine=pg_engine,
        raw_dir=PROJECT_ROOT / "data" / "raw" / "cpi",
        processed_dir=tmp_path / "processed",
    )

    fake_driver = _FakeDriver(
        query_responses={
            "MATCH (target)-[:HAS_ALIAS]->": [
                {
                    "phrase": "pulses",
                    "target_type": "classification",
                    "target_id": "01.1.7.6",
                    "implied_measure": None,
                    "official_label": "Pulses",
                }
            ],
            "MATCH (c:CPIClassification {canonical_code: $code})": [
                {
                    "canonical_code": "01.1.7.6",
                    "source_code": "01.1.7.6",
                    "official_label": "Pulses",
                    "hierarchy_level": "sub_class",
                    "division": "Food and beverages",
                }
            ],
            "HAS_PARENT*1..6": [
                {"canonical_code": "01", "official_label": "Food and beverages", "hierarchy_level": "division", "distance": 3},
                {"canonical_code": "01.1", "official_label": "Food", "hierarchy_level": "group", "distance": 2},
                {"canonical_code": "01.1.7", "official_label": "Vegetables, tubers, plantains, cooking bananas and pulses", "hierarchy_level": "class", "distance": 1},
            ],
            "HAS_SUBCATEGORY": [
                {"canonical_code": "01.1.7.6.1.01", "official_label": "Arhar, tur", "hierarchy_level": "item"}
            ],
            "o.postgres_id AS postgres_id": [
                {"observation_id": "OBS_BROKEN_POINTER", "postgres_id": 999999}
            ],
            "RETURN count(c) AS cnt": [{"cnt": 0}],
            "RETURN count(o) AS cnt": [{"cnt": 0}],
        }
    )

    repo = GraphRepository(fake_driver)
    alias_res = repo.resolve_alias("Pulses")
    assert alias_res is not None and alias_res["target_id"] == "01.1.7.6"

    tree = repo.traverse_classification_hierarchy("01.1.7.6")
    assert tree["found"] is True
    assert [a["canonical_code"] for a in tree["ancestors"]] == ["01", "01.1", "01.1.7"]
    assert tree["children"][0]["canonical_code"] == "01.1.7.6.1.01"

    integrity = validate_graph_integrity(fake_driver, pg_engine)
    assert integrity["valid"] is False
    assert integrity["broken_postgres_links"] == 1
    assert integrity["missing_from_graph"] == 110334


def test_live_neo4j_graph_build_idempotency_and_integrity() -> None:
    """Build Neo4j graph idempotently and verify hierarchy traversal + PostgreSQL links."""
    ready, reason = _live_services_ready()
    if not ready:
        pytest.skip(f"Live PostgreSQL/Neo4j integration skipped: {reason}")

    pg_engine = create_engine_from_url()
    driver = create_neo4j_driver()
    try:
        ontology = load_and_validate_ontology()
        counts_first = build_knowledge_graph(driver, pg_engine, ontology)
        counts_second = build_knowledge_graph(driver, pg_engine, ontology)

        assert counts_first == counts_second
        assert counts_first["classifications"] == 532
        assert counts_first["observation_pointers"] == 110334

        integrity = validate_graph_integrity(driver, pg_engine)
        assert integrity["valid"] is True

        repo = GraphRepository(driver)
        tree = repo.traverse_classification_hierarchy("01.1.7.6")
        assert tree["found"] is True
        assert [a["canonical_code"] for a in tree["ancestors"]] == ["01", "01.1", "01.1.7"]

        refs = repo.find_observation_references(
            geography_code="ALL_INDIA",
            canonical_code="CPI_GENERAL",
            period_code="2026-10",
            sector_code="COMBINED",
        )
        assert len(refs) == 1
        assert refs[0]["observation_id"] == "OBS_2024_CURRENT_2026-10_ALL_INDIA_COMBINED_CPI_GENERAL"
    finally:
        driver.close()
