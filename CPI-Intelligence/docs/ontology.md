# Layer B — Semantic Standards & Custom CPI Ontology

## 1. Semantic Standards Mapping

| Standard | CPI Application | Machine-Readable Spec |
|---|---|---|
| **SKOS** | Official MoSPI classifications (`prefLabel`), unambiguous synonyms (`altLabel`), COICOP codes (`notation`), and broader/narrower hierarchy | [semantic_mappings.yaml](file:///D:/Internship-New-Venture/CPI-Intelligence/ontology/semantic_mappings.yaml) |
| **RDF Data Cube (`qb`)** | `DataStructureDefinition` separating dimensions (`geography`, `sector`, `classification`, `period`), measures (`index_value`, `inflation_rate`), and `release_status` attribute | [semantic_mappings.yaml](file:///D:/Internship-New-Venture/CPI-Intelligence/ontology/semantic_mappings.yaml) |
| **PROV-O** | End-to-end provenance from the 10 raw MoSPI CSV `prov:Entity` sources through `LayerAConsolidationActivity` to `observation_id` | [sample_cpi_semantic.ttl](file:///D:/Internship-New-Venture/CPI-Intelligence/ontology/sample_cpi_semantic.ttl) |
| **DCAT** | Dataset cataloguing across all 10 MoSPI CSV files and their `text/csv` distributions | [sample_cpi_semantic.ttl](file:///D:/Internship-New-Venture/CPI-Intelligence/ontology/sample_cpi_semantic.ttl) |

## 2. Custom CPI Ontology (`YAML` + `Pydantic`)

- **Core Ontology Definition:** [cpi_ontology.yaml](file:///D:/Internship-New-Venture/CPI-Intelligence/ontology/cpi_ontology.yaml)
- **Source-Grounded Classification Taxonomy (`220` concepts):** [classifications_taxonomy.yaml](file:///D:/Internship-New-Venture/CPI-Intelligence/ontology/classifications_taxonomy.yaml)
- **Pydantic Validators:** [ontology_models.py](file:///D:/Internship-New-Venture/CPI-Intelligence/backend/ontology_models.py)

### Core Classes & Properties
- **Classes:** `StatisticalIndicator`, `CPIClassification`, `StatisticalObservation`, `Geography`, `TimePeriod`, `Sector`, `Measure`, `Dataset`.
- **Properties:** `base_year`, `indicator_code`, `classification_code`, `official_label`, `alternative_label`, `geography_code`, `sector_code`, `period`, `index_value`, `inflation_rate`, `unit`, `source`, `release_status`, `observation_id`.
- **Non-Causal Relationships:** `HAS_CLASSIFICATION`, `HAS_SUBCATEGORY`, `HAS_OBSERVATION`, `MEASURED_FOR`, `HAS_REFERENCE_PERIOD`, `HAS_SECTOR`, `DERIVED_FROM`, `HAS_PARENT`, `HAS_CHILD`, `HAS_ALIAS` (all validated `causal = false`).

### Alias Governance & Ambiguity Guardrails
- **Unambiguous Aliases (`36`):** Map verified terms (`"all india"`, `"tamil nadu"`, `"general cpi"`, `"food and beverages"`, `"pulses"`, `"onion"`, `"tomato"`, etc.) to canonical ontology IDs.
- **Ambiguous Phrases (`11`):** Colloquial or overlapping phrases (`"cpi value"`, `"food"`, `"food cpi"`, `"food prices"`, `"food inflation"`, `"tea"`, `"coffee"`, `"rice"`, `"wheat"`, `"sugar"`, `"milk"`) are isolated in `ambiguous_phrases` with explicit candidate IDs and clarification prompts so the system never guesses silently.

### Enforced Semantic Rules (`10`)
1. `RULE_01_MEASURE_SEPARATION` — Index value and inflation rate are distinct measures.
2. `RULE_02_UNIT_DISTINCTION` — Percentage rates and index levels (`2024=100`) cannot share an unlabeled axis.
3. `RULE_03_NULL_NOT_ZERO` — Missing numerical values are never substituted with `0`.
4. `RULE_04_VALID_PERIOD` — Observations require valid `YYYY-MM` periods.
5. `RULE_05_VERIFIED_GEOGRAPHY` — Geographies must resolve to `ALL_INDIA` or `TAMIL_NADU`.
6. `RULE_06_VERIFIED_CLASSIFICATION` — Categories must resolve to official taxonomy codes.
7. `RULE_07_RELEASE_STATUS_PRESERVED` — `source_release_status` and `reference_release_status` remain distinct.
8. `RULE_08_NO_PARENT_CHILD_SUBSTITUTION` — Parent categories (`01`) are not interchangeable with child categories (`01.1`).
9. `RULE_09_NO_CAUSAL_INFERENCE` — Classification hierarchy edges never imply economic causation.
10. `RULE_10_NO_AMBIGUOUS_ALIAS_COLLAPSE` — Ambiguous phrases cannot appear in unambiguous `aliases`.

## 3. Generation & Validation Commands

```powershell
cd D:\Internship-New-Venture\CPI-Intelligence
python scripts/generate_ontology.py
pytest tests/test_layer_b_ontology.py -v
```
