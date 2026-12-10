"""Build verified CPI classification taxonomy and export standard SKOS/QB/PROV-O/DCAT Turtle."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from backend.config import PROJECT_ROOT
from backend.data_pipeline import FILE_DESCRIPTIONS, _resolve_parent_canonical_code
from backend.ontology_models import CPIModelOntology, TAXONOMY_PATH, load_and_validate_ontology

SAMPLE_TTL_PATH = PROJECT_ROOT / "ontology" / "sample_cpi_semantic.ttl"


def _ttl_escape(value: str) -> str:
    """Escape a string literal for safe W3C Turtle serialization."""
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _uri_safe(identifier: str) -> str:
    """Normalize an identifier for Turtle local names."""
    return identifier.replace(".", "_").replace(" ", "_").replace("-", "_")


def build_taxonomy_from_master(
    master_csv_path: Path | None = None,
    output_yaml_path: Path = TAXONOMY_PATH,
) -> dict[str, Any]:
    """Generate classifications_taxonomy.yaml directly from consolidated MoSPI source data."""
    src = master_csv_path or (PROJECT_ROOT / "data" / "processed" / "cpi_master.csv")
    df = pd.read_csv(src, dtype={"code": "string", "canonical_code": "string"})

    cls_df = df[
        ["canonical_code", "code", "official_label", "hierarchy_level", "division", "group", "class", "sub_class"]
    ].drop_duplicates()

    level_order = {"headline": 0, "division": 1, "group": 2, "class": 3, "sub_class": 4, "item": 5}
    cls_df = cls_df.assign(_order=cls_df["hierarchy_level"].map(level_order)).sort_values(["_order", "canonical_code"])

    def _none_if_na(val: Any) -> str | None:
        return None if pd.isna(val) else str(val)

    tuple_to_code = {
        (
            r["hierarchy_level"],
            _none_if_na(r["division"]),
            _none_if_na(r["group"]),
            _none_if_na(r["class"]),
            _none_if_na(r["sub_class"]),
        ): str(r["canonical_code"])
        for _, r in cls_df.iterrows()
    }

    records: list[dict[str, Any]] = []
    for _, r in cls_df.iterrows():
        records.append(
            {
                "canonical_code": str(r["canonical_code"]),
                "source_code": _none_if_na(r["code"]),
                "official_label": str(r["official_label"]),
                "hierarchy_level": str(r["hierarchy_level"]),
                "parent_code": _resolve_parent_canonical_code(r, tuple_to_code),
                "division": str(r["division"]),
            }
        )

    payload = {
        "version": "1.0.0",
        "total_classifications": len(records),
        "classifications": records,
    }
    output_yaml_path.parent.mkdir(parents=True, exist_ok=True)
    output_yaml_path.write_text(yaml.safe_dump(payload, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return payload


def export_sample_rdf_turtle(
    ontology: CPIModelOntology,
    master_csv_path: Path | None = None,
    output_ttl_path: Path = SAMPLE_TTL_PATH,
) -> Path:
    """Export SKOS, RDF Data Cube, PROV-O, and DCAT semantic representation in Turtle."""
    src = master_csv_path or (PROJECT_ROOT / "data" / "processed" / "cpi_master.csv")
    df = pd.read_csv(src, dtype={"code": "string", "canonical_code": "string"})

    lines = [
        "@prefix cpi: <https://cpi-intelligence.local/ns/cpi#> .",
        "@prefix skos: <http://www.w3.org/2004/02/skos/core#> .",
        "@prefix qb: <http://purl.org/linked-data/cube#> .",
        "@prefix prov: <http://www.w3.org/ns/prov#> .",
        "@prefix dcat: <http://www.w3.org/ns/dcat#> .",
        "@prefix dcterms: <http://purl.org/dc/terms/> .",
        "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .",
        "",
        "# =============================================================================",
        "# 1. SKOS ConceptScheme & Official MoSPI CPI Classifications",
        "# =============================================================================",
        "cpi:MoSPICPIConceptScheme a skos:ConceptScheme ;",
        '    dcterms:title "MoSPI CPI Classification Scheme (Base Year 2024 = 100)"@en .',
        "",
    ]

    alias_by_cls: dict[str, list[str]] = {}
    for alias in ontology.aliases:
        if alias.target_type == "classification":
            alias_by_cls.setdefault(alias.target_id, []).append(alias.phrase)

    children_by_parent: dict[str, list[str]] = {}
    for concept in ontology.taxonomy.classifications:
        if concept.parent_code:
            children_by_parent.setdefault(concept.parent_code, []).append(concept.canonical_code)

    for concept in ontology.taxonomy.classifications:
        uri = f"cpi:Concept_{_uri_safe(concept.canonical_code)}"
        lines.append(f"{uri} a skos:Concept ;")
        lines.append("    skos:inScheme cpi:MoSPICPIConceptScheme ;")
        lines.append(f'    skos:notation "{_ttl_escape(concept.canonical_code)}" ;')
        lines.append(f'    skos:prefLabel "{_ttl_escape(concept.official_label)}"@en ;')
        for alt in alias_by_cls.get(concept.canonical_code, []):
            lines.append(f'    skos:altLabel "{_ttl_escape(alt)}"@en ;')
        if concept.parent_code:
            lines.append(f"    skos:broader cpi:Concept_{_uri_safe(concept.parent_code)} ;")
        else:
            lines.append("    skos:topConceptOf cpi:MoSPICPIConceptScheme ;")
        for child_code in children_by_parent.get(concept.canonical_code, []):
            lines.append(f"    skos:narrower cpi:Concept_{_uri_safe(child_code)} ;")
        lines[-1] = lines[-1][:-1] + "."
        lines.append("")

    lines.extend(
        [
            "# =============================================================================",
            "# 2. RDF Data Cube DataStructureDefinition, DataSet & Sample Observations",
            "# =============================================================================",
            "cpi:dimGeography a qb:DimensionProperty ;",
            '    dcterms:title "Geography"@en .',
            "cpi:dimSector a qb:DimensionProperty ;",
            '    dcterms:title "Sector"@en .',
            "cpi:dimClassification a qb:DimensionProperty ;",
            '    dcterms:title "CPI Classification"@en .',
            "cpi:dimPeriod a qb:DimensionProperty ;",
            '    dcterms:title "Reference Period (YYYY-MM)"@en .',
            "cpi:measureIndexValue a qb:MeasureProperty ;",
            '    dcterms:title "CPI Index Value (2024=100)"@en .',
            "cpi:measureInflationRate a qb:MeasureProperty ;",
            '    dcterms:title "CPI Inflation Rate (%)"@en .',
            "cpi:attrReleaseStatus a qb:AttributeProperty ;",
            '    dcterms:title "Release Status"@en .',
            "",
            "cpi:CPI_DSD a qb:DataStructureDefinition ;",
            "    qb:component [ qb:dimension cpi:dimGeography ] ;",
            "    qb:component [ qb:dimension cpi:dimSector ] ;",
            "    qb:component [ qb:dimension cpi:dimClassification ] ;",
            "    qb:component [ qb:dimension cpi:dimPeriod ] ;",
            "    qb:component [ qb:measure cpi:measureIndexValue ] ;",
            "    qb:component [ qb:measure cpi:measureInflationRate ] ;",
            "    qb:component [ qb:attribute cpi:attrReleaseStatus ] .",
            "",
            "cpi:MoSPI_CPI_2024_DataSet a qb:DataSet ;",
            '    dcterms:title "MoSPI CPI Master Dataset (Base Year 2024 = 100)"@en ;',
            "    qb:structure cpi:CPI_DSD .",
            "",
            "# =============================================================================",
            "# 3. PROV-O Transformation Activity & DCAT Catalog",
            "# =============================================================================",
            "cpi:LayerAPipelineAgent a prov:SoftwareAgent ;",
            '    dcterms:title "CPI Intelligence Layer A Data Pipeline"@en .',
            "",
            "cpi:LayerAConsolidationActivity a prov:Activity ;",
            "    prov:wasAssociatedWith cpi:LayerAPipelineAgent ;",
            '    dcterms:description "Standardize, deduplicate, and load MoSPI CPI CSV files into PostgreSQL"@en .',
            "",
            "cpi:MoSPICPICatalog a dcat:Catalog ;",
            '    dcterms:title "MoSPI CPI Supplied Datasets Catalog"@en ;',
        ]
    )

    lineage_path = src.parent / "cpi_lineage_manifest.csv"
    if lineage_path.exists():
        lineage_df = pd.read_csv(lineage_path)
        source_files = sorted(lineage_df["source_filename"].dropna().unique().tolist())
    else:
        source_files = sorted(FILE_DESCRIPTIONS.keys())
    for fname in source_files:
        lines.append(f"    dcat:dataset cpi:Dataset_{_uri_safe(Path(fname).stem)} ;")
    lines[-1] = lines[-1][:-1] + "."
    lines.append("")

    for fname in source_files:
        ds_id = f"cpi:Dataset_{_uri_safe(Path(fname).stem)}"
        dist_id = f"cpi:Dist_{_uri_safe(Path(fname).stem)}"
        desc = FILE_DESCRIPTIONS.get(fname, "MoSPI CPI CSV dataset")
        lines.extend(
            [
                f"{ds_id} a dcat:Dataset, prov:Entity ;",
                f'    dcterms:title "{_ttl_escape(fname)}"@en ;',
                f'    dcterms:description "{_ttl_escape(desc)}"@en ;',
                '    dcterms:publisher "MoSPI eSankhyiki"@en ;',
                f"    dcat:distribution {dist_id} .",
                "",
                f"{dist_id} a dcat:Distribution ;",
                f'    dcat:downloadURL "{_ttl_escape(fname)}" ;',
                '    dcat:mediaType "text/csv" .',
                "",
            ]
        )

    benchmark_ids = [
        "OBS_2024_CURRENT_2026-10_ALL_INDIA_COMBINED_CPI_GENERAL",
        "OBS_2024_CURRENT_2026-09_ALL_INDIA_COMBINED_CPI_GENERAL",
        "OBS_2024_CURRENT_2026-10_ALL_INDIA_COMBINED_01",
        "OBS_2024_CURRENT_2026-10_TAMIL_NADU_COMBINED_CPI_GENERAL",
    ]
    sample_rows = df[df["observation_id"].isin(benchmark_ids)].to_dict("records")
    for r in sample_rows:
        obs_uri = f"cpi:{_uri_safe(r['observation_id'])}"
        src_ds_uri = f"cpi:Dataset_{_uri_safe(Path(r['source_filename']).stem)}"
        lines.extend(
            [
                f"{obs_uri} a qb:Observation, prov:Entity ;",
                "    qb:dataSet cpi:MoSPI_CPI_2024_DataSet ;",
                f'    cpi:dimGeography "{_ttl_escape(r["geography_code"])}" ;',
                f'    cpi:dimSector "{_ttl_escape(r["sector_code"])}" ;',
                f"    cpi:dimClassification cpi:Concept_{_uri_safe(r['canonical_code'])} ;",
                f'    cpi:dimPeriod "{_ttl_escape(r["period_code"])}"^^xsd:gYearMonth ;',
                f'    cpi:measureIndexValue "{float(r["index"]):.2f}"^^xsd:decimal ;',
                f'    cpi:measureInflationRate "{float(r["inflation"]):.2f}"^^xsd:decimal ;',
                f'    cpi:attrReleaseStatus "{_ttl_escape(r["reference_release_status"])}" ;',
                f"    prov:wasDerivedFrom {src_ds_uri} ;",
                "    prov:wasGeneratedBy cpi:LayerAConsolidationActivity .",
                "",
            ]
        )

    output_ttl_path.parent.mkdir(parents=True, exist_ok=True)
    output_ttl_path.write_text("\n".join(lines), encoding="utf-8")
    return output_ttl_path


def generate_all_ontology_artifacts() -> tuple[CPIModelOntology, Path]:
    """Build taxonomy from source data, validate full ontology, and export sample RDF Turtle."""
    build_taxonomy_from_master()
    ontology = load_and_validate_ontology()
    ttl_path = export_sample_rdf_turtle(ontology)
    return ontology, ttl_path
