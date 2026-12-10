"""Pydantic v2 models and validators for the custom CPI ontology and taxonomy."""

from __future__ import annotations

from pathlib import Path
from typing import Literal, Optional

import yaml
from pydantic import BaseModel, Field, model_validator

from backend.config import PROJECT_ROOT

ONTOLOGY_PATH = PROJECT_ROOT / "ontology" / "cpi_ontology.yaml"
TAXONOMY_PATH = PROJECT_ROOT / "ontology" / "classifications_taxonomy.yaml"
MAPPINGS_PATH = PROJECT_ROOT / "ontology" / "semantic_mappings.yaml"


class OntologyClassDef(BaseModel):
    """Definition of an ontology class."""

    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    required_properties: list[str] = Field(min_length=1)


class OntologyPropertyDef(BaseModel):
    """Definition of an ontology property."""

    name: str = Field(min_length=1)
    data_type: str = Field(min_length=1)
    description: str = Field(min_length=1)


class OntologyRelationshipDef(BaseModel):
    """Definition of a non-causal semantic relationship."""

    name: str = Field(min_length=1)
    from_class: str = Field(min_length=1)
    to_class: str = Field(min_length=1)
    causal: bool = False
    description: str = Field(min_length=1)

    @model_validator(mode="after")
    def ensure_non_causal(self) -> "OntologyRelationshipDef":
        """Enforce Rule 9: classification/ontology edges must not assert causation."""
        if self.causal:
            raise ValueError(f"Relationship '{self.name}' violates semantic rule: causal must be False.")
        return self


class IndicatorConcept(BaseModel):
    """Top-level statistical indicator concept."""

    indicator_code: str
    official_label: str
    base_year: int = Field(ge=1900)
    series: str


class GeographyConcept(BaseModel):
    """Verified geography concept."""

    geography_code: str
    official_label: str
    geography_type: Literal["country", "state"]


class SectorConcept(BaseModel):
    """Verified sector concept."""

    sector_code: str
    official_label: str


class MeasureConcept(BaseModel):
    """Verified statistical measure concept."""

    measure_id: Literal["INDEX_VALUE", "INFLATION_RATE"]
    official_label: str
    unit: str
    column_name: str


class CPIClassificationConcept(BaseModel):
    """Verified MoSPI CPI / COICOP classification concept."""

    canonical_code: str = Field(min_length=1)
    source_code: Optional[str] = None
    official_label: str = Field(min_length=1)
    hierarchy_level: Literal["headline", "division", "group", "class", "sub_class", "item"]
    parent_code: Optional[str] = None
    division: str = Field(min_length=1)


class AliasEntry(BaseModel):
    """Unambiguous alias mapping from user terminology to a canonical concept."""

    phrase: str = Field(min_length=1)
    target_type: Literal["indicator", "geography", "sector", "measure", "classification"]
    target_id: str = Field(min_length=1)
    implied_measure: Optional[Literal["INDEX_VALUE", "INFLATION_RATE"]] = None


class AmbiguousPhraseEntry(BaseModel):
    """Ambiguous phrase that requires clarification rather than silent resolution."""

    phrase: str = Field(min_length=1)
    ambiguity_type: str = Field(min_length=1)
    candidate_ids: list[str] = Field(min_length=2)
    implied_measure: Optional[Literal["INDEX_VALUE", "INFLATION_RATE"]] = None
    clarification_prompt: str = Field(min_length=1)


class SemanticRule(BaseModel):
    """Formal semantic guardrail rule."""

    rule_id: str = Field(min_length=1)
    description: str = Field(min_length=1)
    enforcement: str = Field(min_length=1)


class ClassificationTaxonomy(BaseModel):
    """Validated collection of official MoSPI classifications."""

    version: str
    total_classifications: int = Field(ge=1)
    classifications: list[CPIClassificationConcept] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_hierarchy(self) -> "ClassificationTaxonomy":
        """Ensure unique canonical codes, valid parent pointers, and zero cycles."""
        by_code: dict[str, CPIClassificationConcept] = {}
        for item in self.classifications:
            if item.canonical_code in by_code:
                raise ValueError(f"Duplicate canonical_code in taxonomy: '{item.canonical_code}'")
            by_code[item.canonical_code] = item

        if len(by_code) != self.total_classifications:
            raise ValueError(
                f"total_classifications ({self.total_classifications}) != count ({len(by_code)})"
            )

        for item in self.classifications:
            if item.parent_code is None:
                continue
            if item.parent_code == item.canonical_code:
                raise ValueError(f"Self-parent cycle detected on '{item.canonical_code}'")
            if item.parent_code not in by_code:
                raise ValueError(
                    f"Classification '{item.canonical_code}' references missing parent '{item.parent_code}'"
                )

            # Cycle detection along ancestor chain
            visited = {item.canonical_code}
            curr = item.parent_code
            while curr is not None:
                if curr in visited:
                    raise ValueError(f"Hierarchy cycle detected involving '{curr}'")
                visited.add(curr)
                curr = by_code[curr].parent_code

        return self


class CPIModelOntology(BaseModel):
    """Complete validated CPI domain ontology + verified classification taxonomy."""

    version: str
    domain: str
    classes: list[OntologyClassDef] = Field(min_length=1)
    properties: list[OntologyPropertyDef] = Field(min_length=1)
    relationships: list[OntologyRelationshipDef] = Field(min_length=1)
    indicators: list[IndicatorConcept] = Field(min_length=1)
    geographies: list[GeographyConcept] = Field(min_length=1)
    sectors: list[SectorConcept] = Field(min_length=1)
    measures: list[MeasureConcept] = Field(min_length=2)
    aliases: list[AliasEntry] = Field(min_length=1)
    ambiguous_phrases: list[AmbiguousPhraseEntry] = Field(min_length=1)
    semantic_rules: list[SemanticRule] = Field(min_length=10)
    taxonomy: ClassificationTaxonomy

    @model_validator(mode="after")
    def validate_ontology_integrity(self) -> "CPIModelOntology":
        """Enforce cross-entity referential integrity and semantic rules."""
        prop_names = {p.name for p in self.properties}
        for cls_def in self.classes:
            missing = set(cls_def.required_properties) - prop_names
            if missing:
                raise ValueError(f"Class '{cls_def.name}' references undefined properties: {sorted(missing)}")

        measure_map = {m.measure_id: m for m in self.measures}
        if "INDEX_VALUE" not in measure_map or "INFLATION_RATE" not in measure_map:
            raise ValueError("Ontology must define both INDEX_VALUE and INFLATION_RATE measures.")
        if measure_map["INDEX_VALUE"].unit == measure_map["INFLATION_RATE"].unit:
            raise ValueError("Rule 1/2 violation: INDEX_VALUE and INFLATION_RATE cannot share the same unit.")

        valid_targets = {
            "indicator": {i.indicator_code for i in self.indicators},
            "geography": {g.geography_code for g in self.geographies},
            "sector": {s.sector_code for s in self.sectors},
            "measure": set(measure_map.keys()),
            "classification": {c.canonical_code for c in self.taxonomy.classifications},
        }

        seen_aliases: set[str] = set()
        for alias in self.aliases:
            norm = alias.phrase.strip().lower()
            if norm in seen_aliases:
                raise ValueError(f"Duplicate alias phrase: '{alias.phrase}'")
            seen_aliases.add(norm)
            if alias.target_id not in valid_targets[alias.target_type]:
                raise ValueError(
                    f"Alias '{alias.phrase}' points to unknown {alias.target_type} '{alias.target_id}'"
                )

        all_known_ids = set().union(*valid_targets.values())
        for amb in self.ambiguous_phrases:
            norm = amb.phrase.strip().lower()
            if norm in seen_aliases:
                raise ValueError(
                    f"Rule 10 violation: phrase '{amb.phrase}' appears in both aliases and ambiguous_phrases."
                )
            for cid in amb.candidate_ids:
                if cid not in all_known_ids:
                    raise ValueError(
                        f"Ambiguous phrase '{amb.phrase}' references unknown candidate '{cid}'"
                    )

        return self


def load_and_validate_ontology(
    ontology_path: Path = ONTOLOGY_PATH,
    taxonomy_path: Path = TAXONOMY_PATH,
) -> CPIModelOntology:
    """Load YAML ontology and taxonomy files and validate them via Pydantic."""
    ontology_raw = yaml.safe_load(ontology_path.read_text(encoding="utf-8"))
    taxonomy_raw = yaml.safe_load(taxonomy_path.read_text(encoding="utf-8"))
    taxonomy = ClassificationTaxonomy.model_validate(taxonomy_raw)
    return CPIModelOntology.model_validate({**ontology_raw, "taxonomy": taxonomy.model_dump()})
