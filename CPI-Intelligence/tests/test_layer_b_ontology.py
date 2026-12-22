"""Gate 2 (Layer B) tests: semantic mappings, YAML+Pydantic ontology validation, and RDF export."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
import yaml
from pydantic import ValidationError

from backend.config import PROJECT_ROOT
from backend.ontology_models import (
    CPIModelOntology,
    ClassificationTaxonomy,
    OntologyRelationshipDef,
    load_and_validate_ontology,
)
from ontology.rdf_mapper import generate_all_ontology_artifacts


def test_ontology_matches_source_classifications_and_rules() -> None:
    """Ontology taxonomy must contain all classifications in cpi_master.csv plus synthesized ancestors."""
    ontology, ttl_path = generate_all_ontology_artifacts()
    assert ontology.taxonomy.total_classifications == 532
    assert len(ontology.semantic_rules) == 10
    assert ttl_path.exists()

    df = pd.read_csv(PROJECT_ROOT / "data" / "processed" / "cpi_master.csv", dtype={"code": "string", "canonical_code": "string"})
    master_codes = set(df["canonical_code"].unique())
    onto_codes = {c.canonical_code for c in ontology.taxonomy.classifications}
    assert master_codes.issubset(onto_codes)

    # Verify measure unit distinction (Rule 1 & 2)
    measures = {m.measure_id: m for m in ontology.measures}
    assert measures["INDEX_VALUE"].unit != measures["INFLATION_RATE"].unit

    # Verify all relationships are explicitly non-causal (Rule 9)
    assert all(rel.causal is False for rel in ontology.relationships)


def test_pydantic_rejects_causal_relationship() -> None:
    """Rule 9: Any relationship marked causal=True must fail validation."""
    with pytest.raises(ValidationError, match="causal must be False"):
        OntologyRelationshipDef(
            name="CAUSES_INFLATION",
            from_class="CPIClassification",
            to_class="CPIClassification",
            causal=True,
            description="Invalid causal edge",
        )


def test_pydantic_rejects_cycle_and_missing_parent() -> None:
    """Taxonomy validator must reject hierarchy cycles and missing parent pointers."""
    with pytest.raises(ValidationError, match="missing parent"):
        ClassificationTaxonomy(
            version="1.0.0",
            total_classifications=1,
            classifications=[
                {
                    "canonical_code": "01.1",
                    "source_code": "01.1",
                    "official_label": "Food",
                    "hierarchy_level": "group",
                    "parent_code": "01",
                    "division": "Food and beverages",
                }
            ],
        )

    with pytest.raises(ValidationError, match="cycle"):
        ClassificationTaxonomy(
            version="1.0.0",
            total_classifications=2,
            classifications=[
                {
                    "canonical_code": "A",
                    "official_label": "Node A",
                    "hierarchy_level": "division",
                    "parent_code": "B",
                    "division": "Food and beverages",
                },
                {
                    "canonical_code": "B",
                    "official_label": "Node B",
                    "hierarchy_level": "group",
                    "parent_code": "A",
                    "division": "Food and beverages",
                },
            ],
        )


def test_pydantic_rejects_ungrounded_alias_and_ambiguous_collision() -> None:
    """Ontology validator must reject unknown alias targets and ambiguous-phrase collisions."""
    base_onto = yaml.safe_load((PROJECT_ROOT / "ontology" / "cpi_ontology.yaml").read_text(encoding="utf-8"))
    taxonomy = yaml.safe_load((PROJECT_ROOT / "ontology" / "classifications_taxonomy.yaml").read_text(encoding="utf-8"))

    # 1. Alias pointing to invented category code
    bad_alias = {**base_onto, "taxonomy": taxonomy}
    bad_alias["aliases"] = list(base_onto["aliases"]) + [
        {"phrase": "fuel", "target_type": "classification", "target_id": "99.9"}
    ]
    with pytest.raises(ValidationError, match="unknown classification"):
        CPIModelOntology.model_validate(bad_alias)

    # 2. Ambiguous phrase silently added to unambiguous aliases (Rule 10)
    bad_ambig = {**base_onto, "taxonomy": taxonomy}
    bad_ambig["aliases"] = list(base_onto["aliases"]) + [
        {"phrase": "food prices", "target_type": "classification", "target_id": "01"}
    ]
    with pytest.raises(ValidationError, match="Rule 10 violation"):
        CPIModelOntology.model_validate(bad_ambig)

    # 3. Same unit assigned to index and inflation (Rule 1/2)
    bad_units = {**base_onto, "taxonomy": taxonomy}
    bad_units["measures"] = [
        {"measure_id": "INDEX_VALUE", "official_label": "Index", "unit": "percent", "column_name": "index_value"},
        {"measure_id": "INFLATION_RATE", "official_label": "Inflation", "unit": "percent", "column_name": "inflation_rate"},
    ]
    with pytest.raises(ValidationError, match="cannot share the same unit"):
        CPIModelOntology.model_validate(bad_units)


def test_rdf_turtle_and_semantic_mappings_complete() -> None:
    """Verify SKOS, RDF Data Cube, PROV-O, and DCAT artifacts exist and are well-formed."""
    mappings = yaml.safe_load((PROJECT_ROOT / "ontology" / "semantic_mappings.yaml").read_text(encoding="utf-8"))
    assert set(mappings["standards"].keys()) == {"SKOS", "RDF_DATA_CUBE", "PROV_O", "DCAT"}

    _, ttl_path = generate_all_ontology_artifacts()
    ttl = ttl_path.read_text(encoding="utf-8")
    assert "a skos:ConceptScheme ;" in ttl
    assert ttl.count("a skos:Concept ;") == 532
    assert "a qb:DataStructureDefinition ;" in ttl
    assert "a qb:DataSet ;" in ttl
    assert ttl.count("a qb:Observation, prov:Entity ;") == 4
    assert "a dcat:Catalog ;" in ttl
    assert ttl.count("a dcat:Dataset, prov:Entity ;") == 11
    assert "prov:wasDerivedFrom" in ttl
    assert "prov:wasGeneratedBy cpi:LayerAConsolidationActivity" in ttl
