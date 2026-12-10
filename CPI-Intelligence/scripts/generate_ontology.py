"""Generate source-grounded CPI taxonomy, validate ontology, and export sample RDF Turtle."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ontology.rdf_mapper import generate_all_ontology_artifacts


def main() -> int:
    """Build and validate Gate 2 semantic artifacts."""
    ontology, ttl_path = generate_all_ontology_artifacts()
    print(
        f"Validated CPI ontology v{ontology.version}: "
        f"{ontology.taxonomy.total_classifications} classifications, "
        f"{len(ontology.aliases)} unambiguous aliases, "
        f"{len(ontology.ambiguous_phrases)} guarded ambiguous phrases, "
        f"{len(ontology.semantic_rules)} semantic rules."
    )
    print(f"Exported sample SKOS/DataCube/PROV-O/DCAT Turtle to {ttl_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
