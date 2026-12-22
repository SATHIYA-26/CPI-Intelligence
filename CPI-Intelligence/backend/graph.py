"""Layer B Neo4j knowledge graph connection, idempotent loader, queries, and validator."""

from __future__ import annotations

import logging
from typing import Any, Optional

from neo4j import Driver, GraphDatabase
from sqlalchemy import select
from sqlalchemy.engine import Engine

from backend.config import get_settings
from backend.database import (
    CPIObservation,
    Classification,
    Dataset,
    Geography,
    Sector,
    TimePeriod,
    get_session_factory,
)
from backend.ontology_models import CPIModelOntology, load_and_validate_ontology

logger = logging.getLogger("cpi_intelligence.graph")

CONSTRAINT_STATEMENTS = [
    "CREATE CONSTRAINT cpi_indicator_code IF NOT EXISTS FOR (n:StatisticalIndicator) REQUIRE n.indicator_code IS UNIQUE",
    "CREATE CONSTRAINT cpi_classification_code IF NOT EXISTS FOR (n:CPIClassification) REQUIRE n.canonical_code IS UNIQUE",
    "CREATE CONSTRAINT cpi_geography_code IF NOT EXISTS FOR (n:Geography) REQUIRE n.geography_code IS UNIQUE",
    "CREATE CONSTRAINT cpi_sector_code IF NOT EXISTS FOR (n:Sector) REQUIRE n.sector_code IS UNIQUE",
    "CREATE CONSTRAINT cpi_measure_id IF NOT EXISTS FOR (n:Measure) REQUIRE n.measure_id IS UNIQUE",
    "CREATE CONSTRAINT cpi_period_code IF NOT EXISTS FOR (n:TimePeriod) REQUIRE n.period_code IS UNIQUE",
    "CREATE CONSTRAINT cpi_dataset_filename IF NOT EXISTS FOR (n:Dataset) REQUIRE n.source_filename IS UNIQUE",
    "CREATE CONSTRAINT cpi_observation_id IF NOT EXISTS FOR (n:StatisticalObservation) REQUIRE n.observation_id IS UNIQUE",
    "CREATE CONSTRAINT cpi_alias_key IF NOT EXISTS FOR (n:Alias) REQUIRE n.phrase IS UNIQUE",
    "CREATE CONSTRAINT cpi_ambiguous_phrase IF NOT EXISTS FOR (n:AmbiguousTerm) REQUIRE n.phrase IS UNIQUE",
]


def create_neo4j_driver(
    uri: str | None = None,
    user: str | None = None,
    password: str | None = None,
) -> Driver:
    """Create a Neo4j driver from settings or explicit credentials."""
    settings = get_settings()
    return GraphDatabase.driver(
        uri or settings.neo4j_uri,
        auth=(user or settings.neo4j_user, password or settings.neo4j_password),
    )


def check_neo4j_connection(driver: Driver | None = None) -> tuple[bool, str]:
    """Verify Neo4j connectivity safely without leaking credentials."""
    own_driver = driver is None
    active = driver or create_neo4j_driver()
    try:
        active.verify_connectivity()
        return True, "ok"
    except Exception as exc:
        return False, type(exc).__name__
    finally:
        if own_driver:
            active.close()


def _chunked(items: list[dict[str, Any]], size: int = 500) -> list[list[dict[str, Any]]]:
    return [items[i : i + size] for i in range(0, len(items), size)]


def build_knowledge_graph(
    driver: Driver,
    pg_engine: Engine,
    ontology: CPIModelOntology | None = None,
) -> dict[str, int]:
    """Idempotently load ontology concepts, hierarchies, aliases, and PostgreSQL pointers into Neo4j."""
    onto = ontology or load_and_validate_ontology()

    with get_session_factory(pg_engine)() as session:
        geos = session.scalars(select(Geography)).all()
        sectors = session.scalars(select(Sector)).all()
        periods = session.scalars(select(TimePeriod)).all()
        datasets = session.scalars(select(Dataset)).all()
        obs_rows = session.execute(
            select(
                CPIObservation.id,
                CPIObservation.observation_id,
                CPIObservation.source_filename,
                CPIObservation.reference_release_status,
                CPIObservation.source_release_status,
                Geography.geography_code,
                Sector.sector_code,
                Classification.canonical_code,
                TimePeriod.period_code,
            )
            .join(Geography, CPIObservation.geography_id == Geography.geography_id)
            .join(Sector, CPIObservation.sector_id == Sector.sector_id)
            .join(Classification, CPIObservation.classification_id == Classification.classification_id)
            .join(TimePeriod, CPIObservation.period_id == TimePeriod.period_id)
        ).all()

    with driver.session() as neo:
        for stmt in CONSTRAINT_STATEMENTS:
            neo.run(stmt).consume()

        # 1. StatisticalIndicator
        neo.run(
            """
            UNWIND $rows AS row
            MERGE (i:StatisticalIndicator {indicator_code: row.indicator_code})
            SET i.official_label = row.official_label,
                i.base_year = row.base_year,
                i.series = row.series
            """,
            rows=[i.model_dump() for i in onto.indicators],
        ).consume()

        # 2. Geographies, Sectors, Measures, TimePeriods, Datasets
        neo.run(
            """
            UNWIND $rows AS row
            MERGE (g:Geography {geography_code: row.geography_code})
            SET g.official_label = row.official_label,
                g.geography_type = row.geography_type
            """,
            rows=[
                {
                    "geography_code": g.geography_code,
                    "official_label": g.official_name,
                    "geography_type": g.geography_type,
                }
                for g in geos
            ],
        ).consume()

        neo.run(
            """
            UNWIND $rows AS row
            MERGE (s:Sector {sector_code: row.sector_code})
            SET s.official_label = row.official_label
            """,
            rows=[{"sector_code": s.sector_code, "official_label": s.official_name} for s in sectors],
        ).consume()

        neo.run(
            """
            UNWIND $rows AS row
            MERGE (m:Measure {measure_id: row.measure_id})
            SET m.official_label = row.official_label,
                m.unit = row.unit,
                m.column_name = row.column_name
            """,
            rows=[m.model_dump() for m in onto.measures],
        ).consume()

        neo.run(
            """
            UNWIND $rows AS row
            MERGE (p:TimePeriod {period_code: row.period_code})
            SET p.year = row.year,
                p.month_num = row.month_num,
                p.month_name = row.month_name
            """,
            rows=[
                {
                    "period_code": p.period_code,
                    "year": p.year,
                    "month_num": p.month_num,
                    "month_name": p.month_name,
                }
                for p in periods
            ],
        ).consume()

        neo.run(
            """
            UNWIND $rows AS row
            MERGE (d:Dataset {source_filename: row.source_filename})
            SET d.dataset_code = row.dataset_code,
                d.dataset_name = row.dataset_name,
                d.base_year = row.base_year,
                d.series = row.series,
                d.publisher = row.publisher,
                d.row_count = row.row_count
            """,
            rows=[
                {
                    "source_filename": d.source_filename,
                    "dataset_code": d.dataset_code,
                    "dataset_name": d.dataset_name,
                    "base_year": d.base_year,
                    "series": d.series,
                    "publisher": d.publisher,
                    "row_count": d.row_count,
                }
                for d in datasets
            ],
        ).consume()

        # 3. CPIClassification nodes & non-causal COICOP hierarchy
        cls_rows = [c.model_dump() for c in onto.taxonomy.classifications]
        neo.run(
            """
            UNWIND $rows AS row
            MERGE (c:CPIClassification {canonical_code: row.canonical_code})
            SET c.source_code = row.source_code,
                c.official_label = row.official_label,
                c.hierarchy_level = row.hierarchy_level,
                c.division = row.division
            """,
            rows=cls_rows,
        ).consume()

        neo.run(
            """
            MATCH (ind:StatisticalIndicator {indicator_code: 'CPI'})
            MATCH (c:CPIClassification)
            WHERE c.hierarchy_level IN ['headline', 'division']
            MERGE (ind)-[:HAS_CLASSIFICATION]->(c)
            """
        ).consume()

        parent_edges = [
            {"child": c.canonical_code, "parent": c.parent_code}
            for c in onto.taxonomy.classifications
            if c.parent_code is not None
        ]
        neo.run(
            """
            UNWIND $rows AS row
            MATCH (child:CPIClassification {canonical_code: row.child})
            MATCH (parent:CPIClassification {canonical_code: row.parent})
            MERGE (parent)-[:HAS_SUBCATEGORY]->(child)
            MERGE (parent)-[:HAS_CHILD]->(child)
            MERGE (child)-[:HAS_PARENT]->(parent)
            """,
            rows=parent_edges,
        ).consume()

        # 4. Aliases & Guarded AmbiguousTerms
        alias_rows = [a.model_dump() for a in onto.aliases]
        neo.run(
            """
            UNWIND $rows AS row
            MERGE (a:Alias {phrase: toLower(row.phrase)})
            SET a.target_type = row.target_type,
                a.target_id = row.target_id,
                a.implied_measure = row.implied_measure
            """,
            rows=alias_rows,
        ).consume()

        for target_type, label, key_prop in [
            ("indicator", "StatisticalIndicator", "indicator_code"),
            ("geography", "Geography", "geography_code"),
            ("sector", "Sector", "sector_code"),
            ("measure", "Measure", "measure_id"),
            ("classification", "CPIClassification", "canonical_code"),
        ]:
            subset = [r for r in alias_rows if r["target_type"] == target_type]
            if subset:
                neo.run(
                    f"""
                    UNWIND $rows AS row
                    MATCH (target:{label} {{{key_prop}: row.target_id}})
                    MATCH (a:Alias {{phrase: toLower(row.phrase)}})
                    MERGE (target)-[:HAS_ALIAS]->(a)
                    """,
                    rows=subset,
                ).consume()

        amb_rows = [a.model_dump() for a in onto.ambiguous_phrases]
        neo.run(
            """
            UNWIND $rows AS row
            MERGE (t:AmbiguousTerm {phrase: toLower(row.phrase)})
            SET t.ambiguity_type = row.ambiguity_type,
                t.candidate_ids = row.candidate_ids,
                t.implied_measure = row.implied_measure,
                t.clarification_prompt = row.clarification_prompt
            WITH t, row
            UNWIND row.candidate_ids AS cid
            OPTIONAL MATCH (c:CPIClassification {canonical_code: cid})
            OPTIONAL MATCH (m:Measure {measure_id: cid})
            FOREACH (_ IN CASE WHEN c IS NOT NULL THEN [1] ELSE [] END |
                MERGE (t)-[:CANDIDATE_CONCEPT]->(c)
            )
            FOREACH (_ IN CASE WHEN m IS NOT NULL THEN [1] ELSE [] END |
                MERGE (t)-[:CANDIDATE_CONCEPT]->(m)
            )
            """,
            rows=amb_rows,
        ).consume()

        # 5. Lightweight StatisticalObservation pointers (NO numerical index/inflation values)
        obs_payload = [
            {
                "postgres_id": int(r.id),
                "observation_id": str(r.observation_id),
                "source_filename": str(r.source_filename),
                "reference_release_status": str(r.reference_release_status),
                "source_release_status": str(r.source_release_status),
                "geography_code": str(r.geography_code),
                "sector_code": str(r.sector_code),
                "canonical_code": str(r.canonical_code),
                "period_code": str(r.period_code),
            }
            for r in obs_rows
        ]
        for batch in _chunked(obs_payload, size=2000):
            neo.run(
                """
                UNWIND $rows AS row
                MERGE (o:StatisticalObservation {observation_id: row.observation_id})
                SET o.postgres_id = row.postgres_id,
                    o.source_filename = row.source_filename,
                    o.reference_release_status = row.reference_release_status,
                    o.source_release_status = row.source_release_status
                WITH o, row
                MATCH (c:CPIClassification {canonical_code: row.canonical_code})
                MATCH (g:Geography {geography_code: row.geography_code})
                MATCH (s:Sector {sector_code: row.sector_code})
                MATCH (p:TimePeriod {period_code: row.period_code})
                MATCH (d:Dataset {source_filename: row.source_filename})
                MERGE (c)-[:HAS_OBSERVATION]->(o)
                MERGE (o)-[:MEASURED_FOR]->(g)
                MERGE (o)-[:HAS_SECTOR]->(s)
                MERGE (o)-[:HAS_REFERENCE_PERIOD]->(p)
                MERGE (o)-[:DERIVED_FROM]->(d)
                """,
                rows=batch,
            ).consume()

        summary_rec = neo.run(
            """
            RETURN
                count { (:CPIClassification) } AS classifications,
                count { (:Geography) } AS geographies,
                count { (:Sector) } AS sectors,
                count { (:Measure) } AS measures,
                count { (:TimePeriod) } AS time_periods,
                count { (:Dataset) } AS datasets,
                count { (:Alias) } AS aliases,
                count { (:AmbiguousTerm) } AS ambiguous_terms,
                count { (:StatisticalObservation) } AS observation_pointers
            """
        ).single()

    counts = dict(summary_rec) if summary_rec else {}
    logger.info("Neo4j knowledge graph summary: %s", counts)
    return counts


class GraphRepository:
    """Reusable Cypher query repository for Layer B semantic operations."""

    def __init__(self, driver: Driver) -> None:
        self.driver = driver

    def find_concept_by_id(self, canonical_code: str) -> Optional[dict[str, Any]]:
        """Return a CPIClassification node by canonical_code."""
        with self.driver.session() as neo:
            rec = neo.run(
                """
                MATCH (c:CPIClassification {canonical_code: $code})
                RETURN c.canonical_code AS canonical_code,
                       c.source_code AS source_code,
                       c.official_label AS official_label,
                       c.hierarchy_level AS hierarchy_level,
                       c.division AS division
                """,
                code=canonical_code,
            ).single()
            return dict(rec) if rec else None

    def resolve_alias(self, phrase: str) -> Optional[dict[str, Any]]:
        """Resolve an unambiguous alias phrase (case-insensitive) to its canonical target."""
        with self.driver.session() as neo:
            rec = neo.run(
                """
                MATCH (target)-[:HAS_ALIAS]->(a:Alias {phrase: toLower($phrase)})
                RETURN a.phrase AS phrase,
                       a.target_type AS target_type,
                       a.target_id AS target_id,
                       a.implied_measure AS implied_measure,
                       target.official_label AS official_label
                """,
                phrase=phrase.strip(),
            ).single()
            return dict(rec) if rec else None

    def check_ambiguous_phrase(self, phrase: str) -> Optional[dict[str, Any]]:
        """Return candidate concepts and clarification prompt if phrase is marked ambiguous."""
        with self.driver.session() as neo:
            rec = neo.run(
                """
                MATCH (t:AmbiguousTerm {phrase: toLower($phrase)})
                OPTIONAL MATCH (t)-[:CANDIDATE_CONCEPT]->(cand)
                RETURN t.phrase AS phrase,
                       t.ambiguity_type AS ambiguity_type,
                       t.candidate_ids AS candidate_ids,
                       t.implied_measure AS implied_measure,
                       t.clarification_prompt AS clarification_prompt,
                       collect(coalesce(cand.official_label, '')) AS candidate_labels
                """,
                phrase=phrase.strip(),
            ).single()
            return dict(rec) if rec else None

    def get_classification_parent(self, canonical_code: str) -> Optional[dict[str, Any]]:
        """Return the direct parent classification if one exists."""
        with self.driver.session() as neo:
            rec = neo.run(
                """
                MATCH (:CPIClassification {canonical_code: $code})-[:HAS_PARENT]->(p:CPIClassification)
                RETURN p.canonical_code AS canonical_code,
                       p.official_label AS official_label,
                       p.hierarchy_level AS hierarchy_level
                """,
                code=canonical_code,
            ).single()
            return dict(rec) if rec else None

    def get_classification_children(self, canonical_code: str) -> list[dict[str, Any]]:
        """Return direct child classifications ordered by canonical_code."""
        with self.driver.session() as neo:
            rows = neo.run(
                """
                MATCH (:CPIClassification {canonical_code: $code})-[:HAS_SUBCATEGORY]->(ch:CPIClassification)
                RETURN ch.canonical_code AS canonical_code,
                       ch.official_label AS official_label,
                       ch.hierarchy_level AS hierarchy_level
                ORDER BY ch.canonical_code
                """,
                code=canonical_code,
            )
            return [dict(r) for r in rows]

    def traverse_classification_hierarchy(self, canonical_code: str) -> dict[str, Any]:
        """Return node metadata, ancestor chain (root -> parent), and direct children."""
        node = self.find_concept_by_id(canonical_code)
        if not node:
            return {"found": False, "canonical_code": canonical_code, "ancestors": [], "children": []}
        with self.driver.session() as neo:
            anc_rows = neo.run(
                """
                MATCH path = (c:CPIClassification {canonical_code: $code})-[:HAS_PARENT*1..6]->(anc:CPIClassification)
                RETURN anc.canonical_code AS canonical_code,
                       anc.official_label AS official_label,
                       anc.hierarchy_level AS hierarchy_level,
                       length(path) AS distance
                ORDER BY distance DESC
                """,
                code=canonical_code,
            )
            ancestors = [
                {
                    "canonical_code": r["canonical_code"],
                    "official_label": r["official_label"],
                    "hierarchy_level": r["hierarchy_level"],
                }
                for r in anc_rows
            ]
        return {
            "found": True,
            "concept": node,
            "ancestors": ancestors,
            "children": self.get_classification_children(canonical_code),
        }

    def get_measure_definition(self, measure_id: str) -> Optional[dict[str, Any]]:
        """Return Measure node metadata including unit and PostgreSQL column name."""
        with self.driver.session() as neo:
            rec = neo.run(
                """
                MATCH (m:Measure {measure_id: $mid})
                RETURN m.measure_id AS measure_id,
                       m.official_label AS official_label,
                       m.unit AS unit,
                       m.column_name AS column_name
                """,
                mid=measure_id,
            ).single()
            return dict(rec) if rec else None

    def find_observation_references(
        self,
        geography_code: str,
        canonical_code: str,
        period_code: str,
        sector_code: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return matching PostgreSQL observation pointers (without numerical values)."""
        with self.driver.session() as neo:
            rows = neo.run(
                """
                MATCH (c:CPIClassification {canonical_code: $cls})-[:HAS_OBSERVATION]->(o:StatisticalObservation)
                MATCH (o)-[:MEASURED_FOR]->(g:Geography {geography_code: $geo})
                MATCH (o)-[:HAS_REFERENCE_PERIOD]->(p:TimePeriod {period_code: $per})
                MATCH (o)-[:HAS_SECTOR]->(s:Sector)
                WHERE $sec IS NULL OR s.sector_code = $sec
                RETURN o.observation_id AS observation_id,
                       o.postgres_id AS postgres_id,
                       s.sector_code AS sector_code,
                       o.source_filename AS source_filename,
                       o.reference_release_status AS reference_release_status
                ORDER BY s.sector_code
                """,
                cls=canonical_code,
                geo=geography_code,
                per=period_code,
                sec=sector_code,
            )
            return [dict(r) for r in rows]

    def find_observation_provenance(self, observation_id: str) -> Optional[dict[str, Any]]:
        """Return provenance and dimension context for an observation pointer."""
        with self.driver.session() as neo:
            rec = neo.run(
                """
                MATCH (o:StatisticalObservation {observation_id: $oid})
                MATCH (c:CPIClassification)-[:HAS_OBSERVATION]->(o)
                MATCH (o)-[:MEASURED_FOR]->(g:Geography)
                MATCH (o)-[:HAS_SECTOR]->(s:Sector)
                MATCH (o)-[:HAS_REFERENCE_PERIOD]->(p:TimePeriod)
                MATCH (o)-[:DERIVED_FROM]->(d:Dataset)
                RETURN o.observation_id AS observation_id,
                       o.postgres_id AS postgres_id,
                       c.canonical_code AS classification_code,
                       c.official_label AS classification_label,
                       g.geography_code AS geography_code,
                       s.sector_code AS sector_code,
                       p.period_code AS period_code,
                       d.dataset_code AS dataset_code,
                       d.source_filename AS source_filename,
                       o.reference_release_status AS reference_release_status
                """,
                oid=observation_id,
            ).single()
            return dict(rec) if rec else None


def validate_graph_integrity(driver: Driver, pg_engine: Engine) -> dict[str, Any]:
    """Validate Neo4j graph structure, acyclicity, zero numeric duplication, and PostgreSQL links."""
    with driver.session() as neo:
        missing_parents = neo.run(
            """
            MATCH (c:CPIClassification)
            WHERE c.hierarchy_level IN ['group', 'class', 'sub_class', 'item']
              AND NOT (c)-[:HAS_PARENT]->(:CPIClassification)
            RETURN count(c) AS cnt
            """
        ).single()["cnt"]

        cycles = neo.run(
            """
            MATCH (c:CPIClassification)-[:HAS_PARENT*1..10]->(c)
            RETURN count(c) AS cnt
            """
        ).single()["cnt"]

        missing_props = neo.run(
            """
            MATCH (c:CPIClassification)
            WHERE c.canonical_code IS NULL OR c.official_label IS NULL OR trim(c.official_label) = ''
            RETURN count(c) AS cnt
            """
        ).single()["cnt"]

        leaked_numbers = neo.run(
            """
            MATCH (o:StatisticalObservation)
            WHERE any(k IN keys(o) WHERE k IN ['index_value', 'inflation_rate'])
            RETURN count(o) AS cnt
            """
        ).single()["cnt"]

        graph_obs = neo.run(
            "MATCH (o:StatisticalObservation) RETURN o.observation_id AS observation_id, o.postgres_id AS postgres_id"
        )
        graph_pairs = {(r["observation_id"], r["postgres_id"]) for r in graph_obs}

    with get_session_factory(pg_engine)() as session:
        pg_pairs = {
            (str(r.observation_id), int(r.id))
            for r in session.execute(select(CPIObservation.observation_id, CPIObservation.id)).all()
        }

    broken_links = len(graph_pairs - pg_pairs)
    missing_from_graph = len(pg_pairs - graph_pairs)

    report = {
        "missing_parent_relationships": int(missing_parents),
        "hierarchy_cycles": int(cycles),
        "missing_required_properties": int(missing_props),
        "leaked_numerical_fields": int(leaked_numbers),
        "broken_postgres_links": broken_links,
        "missing_from_graph": missing_from_graph,
        "graph_observation_pointers": len(graph_pairs),
        "postgres_observations": len(pg_pairs),
        "valid": (
            missing_parents == 0
            and cycles == 0
            and missing_props == 0
            and leaked_numbers == 0
            and broken_links == 0
            and missing_from_graph == 0
        ),
    }
    return report
