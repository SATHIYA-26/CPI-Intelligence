"""Layer B Semantic Intelligence Service: alias resolution, hierarchy traversal, ambiguity detection, and Neo4j fallback."""

from __future__ import annotations

import logging
import re
from typing import Any, Literal, Optional

from neo4j import Driver
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.engine import Engine

from backend.database import (
    CPIObservation,
    Classification,
    Geography,
    Sector,
    TimePeriod,
    get_session_factory,
)
from backend.graph import GraphRepository
from backend.ontology_models import CPIModelOntology, load_and_validate_ontology

logger = logging.getLogger("cpi_intelligence.semantic")

SemanticStatus = Literal[
    "RESOLVED",
    "RESOLVED_WITH_AMBIGUITY",
    "MISSING_FILTERS",
    "AMBIGUOUS_CONCEPT",
    "UNSUPPORTED_CONCEPT",
    "GRAPH_UNAVAILABLE",
]


class SemanticQueryInput(BaseModel):
    """Input extracted dimensions or raw text terms passed from Layer C."""

    raw_text: str = ""
    indicator_term: Optional[str] = "CPI"
    geography_term: Optional[str] = None
    sector_term: Optional[str] = None
    category_term: Optional[str] = None
    measure_term: Optional[str] = None
    period_term: Optional[str] = None


class SemanticContext(BaseModel):
    """Structured semantic resolution context returned to Layer C Query Planning."""

    indicator_id: str = "CPI"
    geography_id: Optional[str] = None
    geography_label: Optional[str] = None
    sector_id: Optional[str] = None
    sector_candidates: list[str] = Field(default_factory=list)
    classification_id: Optional[str] = None
    classification_label: Optional[str] = None
    classification_level: Optional[str] = None
    classification_candidates: list[dict[str, str]] = Field(default_factory=list)
    hierarchy_ancestors: list[dict[str, str]] = Field(default_factory=list)
    hierarchy_children: list[dict[str, str]] = Field(default_factory=list)
    measure_id: Optional[str] = None
    measure_label: Optional[str] = None
    measure_unit: Optional[str] = None
    measure_candidates: list[str] = Field(default_factory=list)
    period_id: Optional[str] = None
    resolved_aliases: list[str] = Field(default_factory=list)
    ambiguous_phrases_detected: list[dict[str, Any]] = Field(default_factory=list)
    unsupported_terms: list[str] = Field(default_factory=list)
    semantic_status: SemanticStatus
    backend_used: Literal["neo4j", "ontology_postgres_fallback"]
    graph_available: bool = True
    relevant_observation_ids: list[str] = Field(default_factory=list)
    relevant_postgres_ids: list[int] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    clarification_prompts: list[str] = Field(default_factory=list)


MONTH_NAME_TO_NUM = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}


def normalize_period_term(period_term: str | None) -> tuple[Optional[str], Optional[str]]:
    """Parse period strings like '2026-10', 'October 2026', 'Oct 2026' into YYYY-MM."""
    if not period_term or not period_term.strip():
        return None, None
    cleaned = period_term.strip()

    iso_match = re.fullmatch(r"(\d{4})[-/](\d{1,2})", cleaned)
    if iso_match:
        yr, mo = int(iso_match.group(1)), int(iso_match.group(2))
        if 1 <= mo <= 12:
            return f"{yr:04d}-{mo:02d}", None
        return None, f"Invalid month number '{mo}' in period '{cleaned}'."

    text_match = re.fullmatch(r"([A-Za-z]+)\s+(\d{4})", cleaned)
    if text_match:
        mo_name, yr_str = text_match.group(1).lower(), text_match.group(2)
        if mo_name in MONTH_NAME_TO_NUM:
            return f"{int(yr_str):04d}-{MONTH_NAME_TO_NUM[mo_name]:02d}", None
        return None, f"Unrecognized month '{text_match.group(1)}' in period '{cleaned}'."

    year_month_text = re.fullmatch(r"(\d{4})\s+([A-Za-z]+)", cleaned)
    if year_month_text:
        yr_str, mo_name = year_month_text.group(1), year_month_text.group(2).lower()
        if mo_name in MONTH_NAME_TO_NUM:
            return f"{int(yr_str):04d}-{MONTH_NAME_TO_NUM[mo_name]:02d}", None

    return None, f"Invalid or incomplete period '{cleaned}'. Please include both month and year (e.g., October 2026)."


class SemanticResolver:
    """Deterministic semantic resolver powered by Neo4j + ontology/PostgreSQL fallback."""

    def __init__(
        self,
        ontology: CPIModelOntology | None = None,
        driver: Driver | None = None,
        pg_engine: Engine | None = None,
    ) -> None:
        self.ontology = ontology or load_and_validate_ontology()
        self.driver = driver
        self.pg_engine = pg_engine

        self._geos_by_code = {g.geography_code: g for g in self.ontology.geographies}
        self._geos_by_label = {g.official_label.lower(): g for g in self.ontology.geographies}
        self._sectors_by_code = {s.sector_code: s for s in self.ontology.sectors}
        self._sectors_by_label = {s.official_label.lower(): s for s in self.ontology.sectors}
        self._measures_by_id = {m.measure_id: m for m in self.ontology.measures}
        self._cls_by_code = {c.canonical_code: c for c in self.ontology.taxonomy.classifications}
        self._cls_by_label: dict[str, list[str]] = {}
        for c in self.ontology.taxonomy.classifications:
            self._cls_by_label.setdefault(c.official_label.lower(), []).append(c.canonical_code)

        self._aliases = {a.phrase.strip().lower(): a for a in self.ontology.aliases}
        self._ambiguous = {a.phrase.strip().lower(): a for a in self.ontology.ambiguous_phrases}

    def _try_neo4j_repo(self) -> Optional[GraphRepository]:
        if self.driver is None:
            return None
        try:
            self.driver.verify_connectivity()
            return GraphRepository(self.driver)
        except Exception as exc:
            logger.warning("Neo4j unavailable during semantic resolution (%s); using fallback.", type(exc).__name__)
            return None

    def _resolve_alias_term(
        self,
        phrase: str,
        repo: Optional[GraphRepository],
    ) -> Optional[dict[str, Any]]:
        norm = phrase.strip().lower()
        if repo is not None:
            try:
                hit = repo.resolve_alias(norm)
                if hit:
                    return hit
            except Exception as exc:
                logger.warning("Neo4j alias lookup failed (%s); falling back to ontology.", type(exc).__name__)
        alias = self._aliases.get(norm)
        if alias:
            return {
                "phrase": alias.phrase,
                "target_type": alias.target_type,
                "target_id": alias.target_id,
                "implied_measure": alias.implied_measure,
            }
        return None

    def _check_ambiguous_term(
        self,
        phrase: str,
        repo: Optional[GraphRepository],
    ) -> Optional[dict[str, Any]]:
        norm = phrase.strip().lower()
        if repo is not None:
            try:
                hit = repo.check_ambiguous_phrase(norm)
                if hit:
                    return hit
            except Exception as exc:
                logger.warning("Neo4j ambiguity lookup failed (%s); falling back to ontology.", type(exc).__name__)
        amb = self._ambiguous.get(norm)
        if amb:
            return {
                "phrase": amb.phrase,
                "ambiguity_type": amb.ambiguity_type,
                "candidate_ids": list(amb.candidate_ids),
                "implied_measure": amb.implied_measure,
                "clarification_prompt": amb.clarification_prompt,
            }
        return None

    def _traverse_hierarchy(
        self,
        canonical_code: str,
        repo: Optional[GraphRepository],
    ) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
        if repo is not None:
            try:
                tree = repo.traverse_classification_hierarchy(canonical_code)
                if tree.get("found"):
                    return tree.get("ancestors", []), tree.get("children", [])
            except Exception as exc:
                logger.warning("Neo4j hierarchy traversal failed (%s); using ontology.", type(exc).__name__)

        # Deterministic ontology taxonomy fallback
        ancestors: list[dict[str, str]] = []
        curr = self._cls_by_code.get(canonical_code)
        while curr and curr.parent_code:
            parent = self._cls_by_code.get(curr.parent_code)
            if not parent:
                break
            ancestors.append(
                {
                    "canonical_code": parent.canonical_code,
                    "official_label": parent.official_label,
                    "hierarchy_level": parent.hierarchy_level,
                }
            )
            curr = parent
        ancestors.reverse()

        children = [
            {
                "canonical_code": c.canonical_code,
                "official_label": c.official_label,
                "hierarchy_level": c.hierarchy_level,
            }
            for c in self.ontology.taxonomy.classifications
            if c.parent_code == canonical_code
        ]
        return ancestors, children

    def _lookup_observation_refs(
        self,
        geography_id: Optional[str],
        classification_id: Optional[str],
        period_id: Optional[str],
        sector_id: Optional[str],
        repo: Optional[GraphRepository],
    ) -> tuple[list[str], list[int], list[str]]:
        """Look up matching observation pointers and valid sectors without reading numerical values."""
        if not (geography_id and classification_id and period_id):
            return [], [], []

        if repo is not None:
            try:
                refs = repo.find_observation_references(
                    geography_code=geography_id,
                    canonical_code=classification_id,
                    period_code=period_id,
                    sector_code=sector_id,
                )
                obs_ids = [r["observation_id"] for r in refs]
                pg_ids = [int(r["postgres_id"]) for r in refs if r.get("postgres_id") is not None]
                sectors = sorted({r["sector_code"] for r in refs if r.get("sector_code")})
                return obs_ids, pg_ids, sectors
            except Exception as exc:
                logger.warning("Neo4j observation ref lookup failed (%s); falling back to PostgreSQL.", type(exc).__name__)

        if self.pg_engine is not None:
            try:
                with get_session_factory(self.pg_engine)() as session:
                    stmt = (
                        select(
                            CPIObservation.observation_id,
                            CPIObservation.id,
                            Sector.sector_code,
                        )
                        .join(Geography, CPIObservation.geography_id == Geography.geography_id)
                        .join(Sector, CPIObservation.sector_id == Sector.sector_id)
                        .join(Classification, CPIObservation.classification_id == Classification.classification_id)
                        .join(TimePeriod, CPIObservation.period_id == TimePeriod.period_id)
                        .where(
                            Geography.geography_code == geography_id,
                            Classification.canonical_code == classification_id,
                            TimePeriod.period_code == period_id,
                        )
                    )
                    if sector_id is not None:
                        stmt = stmt.where(Sector.sector_code == sector_id)
                    rows = session.execute(stmt.order_by(Sector.sector_code)).all()
                    obs_ids = [str(r.observation_id) for r in rows]
                    pg_ids = [int(r.id) for r in rows]
                    sectors = sorted({str(r.sector_code) for r in rows})
                    return obs_ids, pg_ids, sectors
            except Exception as exc:
                logger.warning("PostgreSQL fallback metadata lookup failed (%s).", type(exc).__name__)

        return [], [], []

    def resolve(self, query: SemanticQueryInput) -> SemanticContext:
        """Resolve extracted question terms into a verified SemanticContext."""
        repo = self._try_neo4j_repo()
        graph_available = repo is not None
        backend_used: Literal["neo4j", "ontology_postgres_fallback"] = (
            "neo4j" if graph_available else "ontology_postgres_fallback"
        )

        warnings: list[str] = []
        clarification_prompts: list[str] = []
        resolved_aliases: list[str] = []
        ambiguous_detected: list[dict[str, Any]] = []
        unsupported_terms: list[str] = []

        if self.driver is not None and not graph_available:
            warnings.append(
                "Neo4j knowledge graph is unavailable; semantic resolution used deterministic ontology and PostgreSQL metadata fallback."
            )

        # 1. Geography resolution
        geo_id: Optional[str] = None
        geo_label: Optional[str] = None
        if query.geography_term and query.geography_term.strip():
            g_term = query.geography_term.strip()
            g_upper = "_".join(g_term.upper().split())
            if g_upper in self._geos_by_code:
                geo_id = g_upper
                geo_label = self._geos_by_code[g_upper].official_label
            elif g_term.lower() in self._geos_by_label:
                geo = self._geos_by_label[g_term.lower()]
                geo_id = geo.geography_code
                geo_label = geo.official_label
            else:
                alias_hit = self._resolve_alias_term(g_term, repo)
                if alias_hit and alias_hit["target_type"] == "geography":
                    geo_id = alias_hit["target_id"]
                    geo_label = self._geos_by_code[geo_id].official_label
                    resolved_aliases.append(g_term)
                else:
                    unsupported_terms.append(g_term)
                    warnings.append(f"Geography '{g_term}' is not available in the supplied CPI dataset.")

        # 2. Sector resolution
        sector_id: Optional[str] = None
        if query.sector_term and query.sector_term.strip():
            s_term = query.sector_term.strip()
            s_upper = s_term.upper()
            if s_upper in self._sectors_by_code:
                sector_id = s_upper
            elif s_term.lower() in self._sectors_by_label:
                sector_id = self._sectors_by_label[s_term.lower()].sector_code
            else:
                alias_hit = self._resolve_alias_term(s_term, repo)
                if alias_hit and alias_hit["target_type"] == "sector":
                    sector_id = alias_hit["target_id"]
                    resolved_aliases.append(s_term)
                else:
                    unsupported_terms.append(s_term)
                    warnings.append(f"Sector '{s_term}' is not supported (valid: Combined, Rural, Urban).")

        # 3. Measure resolution (with explicit ambiguity guarding)
        measure_id: Optional[str] = None
        measure_label: Optional[str] = None
        measure_unit: Optional[str] = None
        measure_candidates: list[str] = []
        if query.measure_term and query.measure_term.strip():
            m_term = query.measure_term.strip()
            m_upper = "_".join(m_term.upper().split())
            amb_hit = self._check_ambiguous_term(m_term, repo)
            if amb_hit and "measure" in amb_hit["ambiguity_type"]:
                ambiguous_detected.append(amb_hit)
                measure_candidates = list(amb_hit["candidate_ids"])
                clarification_prompts.append(amb_hit["clarification_prompt"])
            elif m_upper in self._measures_by_id:
                measure_id = m_upper
            else:
                alias_hit = self._resolve_alias_term(m_term, repo)
                if alias_hit and alias_hit["target_type"] == "measure":
                    measure_id = alias_hit["target_id"]
                    resolved_aliases.append(m_term)
                else:
                    unsupported_terms.append(m_term)
                    warnings.append(f"Measure '{m_term}' could not be mapped to Index Value or Inflation Rate.")

        # 4. Category / Classification resolution
        cls_id: Optional[str] = None
        cls_label: Optional[str] = None
        cls_level: Optional[str] = None
        cls_candidates: list[dict[str, str]] = []
        ancestors: list[dict[str, str]] = []
        children: list[dict[str, str]] = []

        if query.category_term and query.category_term.strip():
            c_term = query.category_term.strip()
            c_lower = c_term.lower()

            amb_hit = self._check_ambiguous_term(c_term, repo)
            if amb_hit:
                ambiguous_detected.append(amb_hit)
                clarification_prompts.append(amb_hit["clarification_prompt"])
                if amb_hit.get("implied_measure") and measure_id is None:
                    measure_id = amb_hit["implied_measure"]
                for cid in amb_hit["candidate_ids"]:
                    if cid in self._cls_by_code:
                        c_obj = self._cls_by_code[cid]
                        cls_candidates.append(
                            {
                                "canonical_code": c_obj.canonical_code,
                                "official_label": c_obj.official_label,
                                "hierarchy_level": c_obj.hierarchy_level,
                            }
                        )
            elif c_term in self._cls_by_code:
                cls_id = c_term
            elif c_term.upper() in self._cls_by_code:
                cls_id = c_term.upper()
            elif c_lower in self._cls_by_label:
                matches = self._cls_by_label[c_lower]
                if len(matches) == 1:
                    cls_id = matches[0]
                else:
                    # Multiple COICOP levels share the exact same label (e.g., Eggs 01.1.4.8 sub_class vs 01.1.4.8.1.01 item)
                    for cid in matches:
                        c_obj = self._cls_by_code[cid]
                        cls_candidates.append(
                            {
                                "canonical_code": c_obj.canonical_code,
                                "official_label": c_obj.official_label,
                                "hierarchy_level": c_obj.hierarchy_level,
                            }
                        )
                    clarification_prompts.append(
                        f"'{c_term}' matches multiple classification levels ({', '.join(matches)}). Please specify which level or code you need."
                    )
                    ambiguous_detected.append(
                        {
                            "phrase": c_term,
                            "ambiguity_type": "classification_level",
                            "candidate_ids": matches,
                            "clarification_prompt": clarification_prompts[-1],
                        }
                    )
            else:
                alias_hit = self._resolve_alias_term(c_term, repo)
                if alias_hit and alias_hit["target_type"] == "classification":
                    cls_id = alias_hit["target_id"]
                    resolved_aliases.append(c_term)
                    if alias_hit.get("implied_measure") and measure_id is None:
                        measure_id = alias_hit["implied_measure"]
                else:
                    unsupported_terms.append(c_term)
                    warnings.append(
                        f"Category '{c_term}' could not be mapped to an official CPI classification in the supplied dataset."
                    )

        if cls_id and cls_id in self._cls_by_code:
            cls_obj = self._cls_by_code[cls_id]
            cls_label = cls_obj.official_label
            cls_level = cls_obj.hierarchy_level
            ancestors, children = self._traverse_hierarchy(cls_id, repo)

        if measure_id and measure_id in self._measures_by_id:
            m_obj = self._measures_by_id[measure_id]
            measure_label = m_obj.official_label
            measure_unit = m_obj.unit

        # 5. Period normalization
        period_id, period_err = normalize_period_term(query.period_term)
        if period_err:
            warnings.append(period_err)
            if query.period_term:
                unsupported_terms.append(query.period_term)

        # 6. Observation pointer lookup & sector candidate discovery
        obs_ids, pg_ids, available_sectors = self._lookup_observation_refs(
            geography_id=geo_id,
            classification_id=cls_id,
            period_id=period_id,
            sector_id=sector_id,
            repo=repo,
        )

        sector_candidates = available_sectors if available_sectors else []
        if sector_id is None:
            if len(sector_candidates) > 1:
                warnings.append("Sector not specified and multiple sectors exist.")
                clarification_prompts.append(
                    f"Which sector would you like — {', '.join(s.title() for s in sector_candidates)}?"
                )
            elif len(sector_candidates) == 0 and geo_id == "ALL_INDIA":
                sector_candidates = ["COMBINED", "RURAL", "URBAN"]
                warnings.append("Sector not specified.")
                clarification_prompts.append("Which sector would you like — Combined, Rural, or Urban?")
            elif len(sector_candidates) == 0 and geo_id == "TAMIL_NADU":
                sector_candidates = ["COMBINED"]
                warnings.append("Sector not specified (only Combined exists for Tamil Nadu in supplied data).")
            elif len(sector_candidates) == 1:
                warnings.append(f"Sector not specified; only '{sector_candidates[0]}' exists for this query.")

        # 7. Determine overall SemanticStatus cleanly
        if unsupported_terms:
            status: SemanticStatus = "UNSUPPORTED_CONCEPT"
        elif ambiguous_detected:
            status = "AMBIGUOUS_CONCEPT"
        elif not all([geo_id, cls_id, measure_id, period_id]):
            status = "MISSING_FILTERS"
            if not geo_id:
                clarification_prompts.append("Which geography would you like to check — All India or Tamil Nadu?")
            if not cls_id:
                clarification_prompts.append("Which CPI category would you like (e.g., CPI (General) or Food and beverages)?")
            if not measure_id:
                clarification_prompts.append("Do you want the CPI index value (Base 2024=100) or the inflation rate (%)?")
            if not period_id and not period_err:
                clarification_prompts.append("Which month and year would you like (available: January–October 2026)?")
        elif sector_id is None and len(sector_candidates) > 1:
            status = "RESOLVED_WITH_AMBIGUITY"
        elif self.driver is not None and not graph_available and self.pg_engine is None:
            status = "GRAPH_UNAVAILABLE"
        else:
            status = "RESOLVED"

        return SemanticContext(
            indicator_id="CPI",
            geography_id=geo_id,
            geography_label=geo_label,
            sector_id=sector_id,
            sector_candidates=sector_candidates,
            classification_id=cls_id,
            classification_label=cls_label,
            classification_level=cls_level,
            classification_candidates=cls_candidates,
            hierarchy_ancestors=ancestors,
            hierarchy_children=children,
            measure_id=measure_id,
            measure_label=measure_label,
            measure_unit=measure_unit,
            measure_candidates=measure_candidates,
            period_id=period_id,
            resolved_aliases=resolved_aliases,
            ambiguous_phrases_detected=ambiguous_detected,
            unsupported_terms=unsupported_terms,
            semantic_status=status,
            backend_used=backend_used,
            graph_available=graph_available,
            relevant_observation_ids=obs_ids,
            relevant_postgres_ids=pg_ids,
            warnings=warnings,
            clarification_prompts=clarification_prompts,
        )
