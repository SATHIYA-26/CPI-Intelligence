// =============================================================================
// CPI Intelligence — Neo4j Constraints & Reusable Cypher Queries (Layer B)
// =============================================================================

// 1. Uniqueness Constraints (Idempotent)
CREATE CONSTRAINT cpi_indicator_code IF NOT EXISTS FOR (n:StatisticalIndicator) REQUIRE n.indicator_code IS UNIQUE;
CREATE CONSTRAINT cpi_classification_code IF NOT EXISTS FOR (n:CPIClassification) REQUIRE n.canonical_code IS UNIQUE;
CREATE CONSTRAINT cpi_geography_code IF NOT EXISTS FOR (n:Geography) REQUIRE n.geography_code IS UNIQUE;
CREATE CONSTRAINT cpi_sector_code IF NOT EXISTS FOR (n:Sector) REQUIRE n.sector_code IS UNIQUE;
CREATE CONSTRAINT cpi_measure_id IF NOT EXISTS FOR (n:Measure) REQUIRE n.measure_id IS UNIQUE;
CREATE CONSTRAINT cpi_period_code IF NOT EXISTS FOR (n:TimePeriod) REQUIRE n.period_code IS UNIQUE;
CREATE CONSTRAINT cpi_dataset_filename IF NOT EXISTS FOR (n:Dataset) REQUIRE n.source_filename IS UNIQUE;
CREATE CONSTRAINT cpi_observation_id IF NOT EXISTS FOR (n:StatisticalObservation) REQUIRE n.observation_id IS UNIQUE;
CREATE CONSTRAINT cpi_alias_key IF NOT EXISTS FOR (n:Alias) REQUIRE n.phrase IS UNIQUE;
CREATE CONSTRAINT cpi_ambiguous_phrase IF NOT EXISTS FOR (n:AmbiguousTerm) REQUIRE n.phrase IS UNIQUE;

// 2. Example Traversal: Traverse Food & Beverages hierarchy
// MATCH path = (root:CPIClassification {canonical_code: "01"})-[:HAS_SUBCATEGORY*1..4]->(child:CPIClassification)
// RETURN root.official_label AS root, [n IN nodes(path) | n.canonical_code + ":" + n.official_label] AS lineage;

// 3. Example Alias Resolution
// MATCH (target)-[:HAS_ALIAS]->(a:Alias {phrase: "pulses"})
// RETURN labels(target) AS target_labels, target, a.phrase AS matched_alias;

// 4. Example Observation Pointer Lookup (PostgreSQL provides numerical values)
// MATCH (c:CPIClassification {canonical_code: "CPI_GENERAL"})-[:HAS_OBSERVATION]->(o:StatisticalObservation)
// MATCH (o)-[:MEASURED_FOR]->(g:Geography {geography_code: "TAMIL_NADU"})
// MATCH (o)-[:HAS_REFERENCE_PERIOD]->(p:TimePeriod {period_code: "2026-10"})
// MATCH (o)-[:HAS_SECTOR]->(s:Sector)
// MATCH (o)-[:DERIVED_FROM]->(d:Dataset)
// RETURN o.observation_id, o.postgres_id, s.sector_code, d.source_filename, o.reference_release_status;
