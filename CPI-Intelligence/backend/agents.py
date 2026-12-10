"""Five role implementations for Layer C LangGraph workflow."""

from __future__ import annotations

import logging
import re
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.engine import Engine

from backend.evidence import (
    EvidenceBundle,
    MeasureId,
    OperationType,
    QueryPlan,
    QuestionRequirements,
    SystemStatus,
)
from backend.llm_client import OllamaQwenClient
from backend.ontology_models import CPIModelOntology, load_and_validate_ontology
from backend.query_planner import build_query_plan
from backend.retrieval import execute_retrieval_plan
from backend.semantic import MONTH_NAME_TO_NUM, SemanticContext, SemanticQueryInput, SemanticResolver
from backend.validation import validate_evidence

logger = logging.getLogger("cpi_intelligence.agents")

ExtractionMode = Literal["deterministic", "qwen3_assisted", "qwen3_schema"]

UNSUPPORTED_STATES = [
    "maharashtra",
    "karnataka",
    "kerala",
    "delhi",
    "gujarat",
    "uttar pradesh",
    "west bengal",
    "rajasthan",
    "andhra pradesh",
    "telangana",
    "punjab",
    "bihar",
    "odisha",
    "assam",
    "madhya pradesh",
    "haryana",
]

UNSUPPORTED_CATEGORIES = [
    "fuel and light",
    "fuel",
    "petrol",
    "diesel",
    "electricity",
    "housing",
    "rent",
    "clothing",
    "footwear",
    "education",
    "health",
    "medical",
    "transport",
    "communication",
    "pan, tobacco",
    "tobacco",
    "alcohol",
    "miscellaneous",
]

CAUSAL_PATTERNS = [
    r"\bwhy\s+did\b",
    r"\bcause[ds]?\b",
    r"\bbecause\s+of\b",
    r"\bdue\s+to\b",
    r"\bimpact\s+of\b",
    r"\bled\s+to\b",
    r"\blead\s+to\b",
    r"\bdriven\s+by\b",
    r"\bexplain\s+why\b",
]


class LLMExtractedFields(BaseModel):
    """Strict schema for Qwen3 4B extraction output (never executes raw SQL)."""

    geography: Optional[str] = None
    sector: Optional[str] = None
    category: Optional[str] = None
    measure: Optional[MeasureId] = None
    period: Optional[str] = None
    operation: OperationType = "SINGLE_LOOKUP"
    comparison_periods: list[str] = Field(default_factory=list)
    comparison_geographies: list[str] = Field(default_factory=list)
    comparison_sectors: list[str] = Field(default_factory=list)
    is_causal_question: bool = False


def _extract_periods(text: str) -> tuple[list[str], Optional[str]]:
    """Extract YYYY-MM / Month YYYY periods and detect incomplete/malformed dates."""
    found: list[str] = []

    # 1. Explicit ISO YYYY-MM or YYYY/MM
    for yr, mo in re.findall(r"\b(\d{4})[-/](\d{1,2})\b", text):
        p = f"{yr}-{int(mo):02d}"
        if not (1 <= int(mo) <= 12):
            return [], f"{yr}-{mo}"
        if p not in found:
            found.append(p)

    # 2. Month YYYY (e.g. October 2026, Oct 2026)
    month_pat = "|".join(sorted(MONTH_NAME_TO_NUM.keys(), key=len, reverse=True))
    for mo_str, yr_str in re.findall(rf"\b({month_pat})\s+(\d{{4}})\b", text, flags=re.IGNORECASE):
        mo_num = MONTH_NAME_TO_NUM[mo_str.lower()]
        p = f"{int(yr_str):04d}-{mo_num:02d}"
        if p not in found:
            found.append(p)

    # 3. Malformed DD/MM/YYYY or MM/YYYY with invalid month
    bad_slash = re.search(r"\b(\d{1,2})/(\d{4})\b", text)
    if bad_slash and not found:
        mo = int(bad_slash.group(1))
        yr = bad_slash.group(2)
        if mo < 1 or mo > 12:
            return [], f"{yr}-{mo}"
        found.append(f"{yr}-{mo:02d}")

    # 4. Month name without year (incomplete period)
    if not found:
        month_only = re.search(rf"\b({month_pat})\b", text, flags=re.IGNORECASE)
        if month_only:
            return [], None

    return found, None


def _match_phrase_list(lower_text: str, phrases: list[str]) -> Optional[str]:
    """Return the longest whole-word match from a list of phrases."""
    for phrase in sorted(phrases, key=len, reverse=True):
        if re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", lower_text):
            return phrase
    return None


def parse_question_deterministic(
    question: str,
    ontology: CPIModelOntology | None = None,
    clarification_context: dict[str, Any] | None = None,
) -> QuestionRequirements:
    """Role 1 deterministic rule-based extractor grounded in the CPI ontology."""
    onto = ontology or load_and_validate_ontology()
    text = question.strip()
    lower = text.lower()

    is_causal = any(re.search(pat, lower) for pat in CAUSAL_PATTERNS)

    # Geographies
    geo_matches: list[str] = []
    if re.search(r"\ball[\s-]+india\b|\bindia\b|\bnational\b", lower):
        geo_matches.append("All India")
    if re.search(r"\btamil[\s-]+nadu\b|\btn\b", lower):
        geo_matches.append("Tamil Nadu")
    unsupported_geo = _match_phrase_list(lower, UNSUPPORTED_STATES)
    geography = geo_matches[0] if len(geo_matches) == 1 else None
    if geography is None and unsupported_geo:
        geography = unsupported_geo.title()

    # Sectors
    sector_matches: list[str] = []
    for sec_word, sec_label in [("combined", "Combined"), ("rural", "Rural"), ("urban", "Urban")]:
        if re.search(rf"\b{sec_word}\b", lower):
            sector_matches.append(sec_label)
    sector = sector_matches[0] if len(sector_matches) == 1 else None

    # Measures (check ambiguous 'cpi value' first, then explicit inflation/index)
    measure: Optional[MeasureId] = None
    ambiguous_terms: list[str] = []
    if re.search(r"\bcpi\s+value\b", lower):
        ambiguous_terms.append("cpi value")
    elif re.search(r"\binflation\b|\byoy\b|\bpercentage\b", lower):
        measure = "INFLATION_RATE"
    elif re.search(r"\bindex(\s+value|\s+level|\s+number)?\b", lower):
        measure = "INDEX_VALUE"

    # Categories: check ambiguous phrases, aliases, official labels, then unsupported categories
    amb_phrases = [a.phrase.lower() for a in onto.ambiguous_phrases]
    cls_aliases = [a.phrase.lower() for a in onto.aliases if a.target_type == "classification"]
    cls_labels = [c.official_label.lower() for c in onto.taxonomy.classifications]

    category: Optional[str] = None
    matched_amb = _match_phrase_list(lower, amb_phrases)
    matched_alias = _match_phrase_list(lower, cls_aliases)
    matched_label = _match_phrase_list(lower, cls_labels)
    matched_unsup = _match_phrase_list(lower, UNSUPPORTED_CATEGORIES)

    # Pick the longest/most specific match across sets (so 'food and beverages' beats 'food')
    candidates = [
        (len(m), m, kind)
        for m, kind in [
            (matched_amb, "ambiguous"),
            (matched_alias, "alias"),
            (matched_label, "label"),
            (matched_unsup, "unsupported"),
        ]
        if m is not None
    ]
    if candidates:
        candidates.sort(key=lambda x: x[0], reverse=True)
        _, best_match, best_kind = candidates[0]
        category = best_match
        if best_kind == "ambiguous":
            ambiguous_terms.append(best_match)
    elif re.search(r"\bcpi\b|\bconsumer price index\b", lower) and not matched_unsup:
        # "CPI inflation in Tamil Nadu" defaults to CPI (General) ONLY when no food/item category was named
        if "food" not in lower:
            category = "CPI (General)"

    # Periods & operation
    periods, bad_period = _extract_periods(text)
    period: Optional[str] = bad_period or (periods[0] if len(periods) == 1 else None)

    is_compare = bool(re.search(r"\bcompare\b|\bversus\b|\bvs\.?\b|\bbetween\b|\bdifference\b", lower))
    is_trend = bool(re.search(r"\btrend\b|\bover time\b|\bmonthly\b|\bhistorical\b|\bjan(uary)?\s+to\s+oct", lower))
    is_metadata = bool(re.search(r"\bavailable\s+(periods|months|categories)\b|\bwhich\s+(months|periods|categories)\b", lower))

    operation: OperationType = "SINGLE_LOOKUP"
    comparison_periods: list[str] = []
    comparison_geographies: list[str] = []
    comparison_sectors: list[str] = []
    start_period: Optional[str] = None
    end_period: Optional[str] = None

    if is_metadata:
        operation = "METADATA_LOOKUP"
    elif is_compare and len(periods) >= 2:
        operation = "PERIOD_COMPARISON"
        comparison_periods = periods
        period = None
    elif is_compare and len(geo_matches) >= 2:
        operation = "GEOGRAPHY_COMPARISON"
        comparison_geographies = ["_".join(g.upper().split()) for g in geo_matches]
    elif is_compare and len(sector_matches) >= 2:
        operation = "SECTOR_COMPARISON"
        comparison_sectors = [s.upper() for s in sector_matches]
    elif is_trend:
        operation = "TREND_RETRIEVAL"
        if len(periods) >= 2:
            start_period, end_period = min(periods), max(periods)
        period = None

    # Merge any prior clarification context supplied on a follow-up turn
    if clarification_context:
        geography = clarification_context.get("geography") or geography
        sector = clarification_context.get("sector") or sector
        category = clarification_context.get("category") or category
        measure = clarification_context.get("measure") or measure
        period = clarification_context.get("period") or period

    return QuestionRequirements(
        raw_question=text,
        indicator="CPI",
        geography=geography,
        geography_explicit=geography is not None,
        sector=sector,
        sector_explicit=sector is not None,
        category=category,
        category_explicit=category is not None,
        period=period,
        period_explicit=period is not None,
        measure=measure,
        measure_explicit=measure is not None,
        operation=operation,
        comparison_periods=comparison_periods,
        comparison_geographies=comparison_geographies,
        comparison_sectors=comparison_sectors,
        start_period=start_period,
        end_period=end_period,
        is_causal_question=is_causal,
        ambiguous_terms=ambiguous_terms,
        extraction_method="deterministic",
    )


def role_question_understanding(
    question: str,
    mode: ExtractionMode = "deterministic",
    ontology: CPIModelOntology | None = None,
    llm_client: OllamaQwenClient | None = None,
    clarification_context: dict[str, Any] | None = None,
) -> QuestionRequirements:
    """Role 1: Extract structured QuestionRequirements (deterministic or Qwen3 4B validated)."""
    det = parse_question_deterministic(question, ontology=ontology, clarification_context=clarification_context)
    if mode == "deterministic":
        return det

    client = llm_client or OllamaQwenClient()
    schema = LLMExtractedFields.model_json_schema() if mode == "qwen3_schema" else None
    sys_prompt = (
        "Extract CPI statistical dimensions from the user question into JSON. "
        "Fields: geography, sector, category, measure (INDEX_VALUE or INFLATION_RATE), "
        "period (YYYY-MM), operation, comparison_periods, comparison_geographies, "
        "comparison_sectors, is_causal_question. Use null when absent. Never invent data."
    )
    raw_json, err = client.chat_json(sys_prompt, question, json_schema=schema)
    if err or raw_json is None:
        return det.model_copy(update={"extraction_method": "qwen3_4b_fallback"})

    try:
        parsed = LLMExtractedFields.model_validate(raw_json)
    except ValidationError:
        return det.model_copy(update={"extraction_method": "qwen3_4b_fallback"})

    # Deterministic validation guardrail: preserve deterministic ambiguity/causal flags
    return QuestionRequirements(
        raw_question=question,
        indicator="CPI",
        geography=parsed.geography or det.geography,
        geography_explicit=bool(parsed.geography or det.geography),
        sector=parsed.sector or det.sector,
        sector_explicit=bool(parsed.sector or det.sector),
        category=det.category if det.ambiguous_terms else (parsed.category or det.category),
        category_explicit=bool(parsed.category or det.category),
        period=parsed.period or det.period,
        period_explicit=bool(parsed.period or det.period),
        measure=None if "cpi value" in det.ambiguous_terms else (parsed.measure or det.measure),
        measure_explicit=bool(parsed.measure or det.measure),
        operation=parsed.operation if parsed.operation != "SINGLE_LOOKUP" else det.operation,
        comparison_periods=parsed.comparison_periods or det.comparison_periods,
        comparison_geographies=parsed.comparison_geographies or det.comparison_geographies,
        comparison_sectors=parsed.comparison_sectors or det.comparison_sectors,
        start_period=det.start_period,
        end_period=det.end_period,
        is_causal_question=det.is_causal_question or parsed.is_causal_question,
        ambiguous_terms=det.ambiguous_terms,
        extraction_method="qwen3_4b",
    )


def role_semantic_reasoning(
    requirements: QuestionRequirements,
    resolver: SemanticResolver,
) -> SemanticContext:
    """Role 2: Resolve terminology, aliases, COICOP hierarchy, and ambiguities via Layer B."""
    measure_term: Optional[str] = requirements.measure
    if "cpi value" in requirements.ambiguous_terms:
        measure_term = "cpi value"
    elif requirements.measure == "INFLATION_RATE":
        measure_term = "INFLATION_RATE"
    elif requirements.measure == "INDEX_VALUE":
        measure_term = "INDEX_VALUE"

    return resolver.resolve(
        SemanticQueryInput(
            raw_text=requirements.raw_question,
            indicator_term=requirements.indicator,
            geography_term=requirements.geography,
            sector_term=requirements.sector,
            category_term=requirements.category,
            measure_term=measure_term,
            period_term=requirements.period,
        )
    )


def role_query_planning(
    requirements: QuestionRequirements,
    semantic: SemanticContext,
) -> QueryPlan:
    """Role 3: Select an approved retrieval function and construct a typed QueryPlan."""
    return build_query_plan(requirements, semantic)


def role_retrieval_and_validation(
    plan: QueryPlan,
    pg_engine: Engine,
    requested_measure: Optional[MeasureId] = None,
) -> EvidenceBundle:
    """Role 4: Execute parameterized SQL over PostgreSQL and validate evidence & provenance."""
    if plan.plan_status != "READY" or not plan.function_name:
        return EvidenceBundle(
            status=SystemStatus.INVALID_RESULT,
            error_message=plan.rejection_reason or "Query plan is not executable.",
            validation_events=["PLAN_NOT_READY"],
        )
    result = execute_retrieval_plan(pg_engine, plan.function_name, plan.filters)
    return validate_evidence(plan, result, requested_measure=requested_measure)


def role_answer_generation(
    requirements: QuestionRequirements,
    semantic: SemanticContext,
    plan: QueryPlan,
    bundle: Optional[EvidenceBundle],
    status: SystemStatus,
    clarification_question: Optional[str] = None,
    error_message: Optional[str] = None,
) -> str:
    """Role 5: Generate an answer strictly grounded in validated evidence or explicit refusal/clarification."""
    if status == SystemStatus.NEEDS_CLARIFICATION:
        return clarification_question or "Please provide additional details so I can retrieve the exact CPI statistic."

    if status == SystemStatus.UNSUPPORTED_REQUEST:
        if requirements.is_causal_question:
            return (
                "CPI observations alone cannot establish economic causation (for example, whether one price "
                "component caused headline inflation to rise). I can retrieve official CPI index levels, "
                "inflation rates, or category trends from the supplied 2026 MoSPI dataset instead."
            )
        reason = plan.rejection_reason or "; ".join(semantic.warnings) or "This request is not supported by the supplied CPI dataset."
        return f"I cannot answer that request from the available CPI dataset: {reason}"

    if status == SystemStatus.TOOL_ERROR:
        return "I'm temporarily unable to retrieve the CPI data because the database is unavailable. Please try again."

    if status == SystemStatus.NO_DATA:
        return (
            "I couldn't find a matching observation in the available CPI dataset "
            "(coverage: All India and Tamil Nadu, January–October 2026). I cannot provide a verified value."
        )

    if status == SystemStatus.INVALID_RESULT or bundle is None:
        if bundle and "MISSING_NUMERICAL_VALUE" in bundle.validation_events:
            return (
                "The observation exists, but the requested numerical value is missing in the available dataset. "
                "I cannot verify the requested figure."
            )
        return (
            "The retrieved records failed evidence validation and could not be safely verified. "
            f"Details: {error_message or (bundle.error_message if bundle else 'Validation failure')}."
        )

    # Metadata answers
    if bundle.metadata_result is not None:
        if "periods" in bundle.metadata_result:
            periods = [p["period_code"] for p in bundle.metadata_result["periods"]]
            return f"Available CPI periods for this selection ({len(periods)}): {', '.join(periods)}."
        if "categories" in bundle.metadata_result:
            cats = bundle.metadata_result["categories"]
            preview = ", ".join(f"{c['official_label']} ({c['canonical_code']})" for c in cats[:10])
            suffix = f" (and {len(cats) - 10} more)" if len(cats) > 10 else ""
            return f"Available CPI categories ({len(cats)}): {preview}{suffix}."

    if not bundle.records:
        return "No verified CPI observations were returned."

    # Single-point observation answer
    if len(bundle.records) == 1 and not bundle.partial_comparison:
        r = bundle.records[0]
        unit_suffix = "%" if r.measure_id == "INFLATION_RATE" else f" ({r.unit})"
        release_note = f" [{r.release_status_display}]" if r.release_status_display != "unknown" else ""
        limitation = ""
        if not semantic.graph_available and semantic.warnings:
            limitation = " Note: Resolved using ontology/PostgreSQL fallback because the knowledge graph was unavailable."
        return (
            f"For {r.geography} ({r.sector}) — {r.category} in {r.month_name} {r.year} ({r.period}){release_note}, "
            f"the {r.measure} is {r.value:.2f}{unit_suffix}. "
            f"Source: {r.source_file} (Observation ID: {r.observation_id}).{limitation}"
        )

    # Multi-record / comparison / trend answer
    lines: list[str] = []
    first = bundle.records[0]
    lines.append(
        f"Verified {first.measure} observations ({first.unit}) for {first.category}:"
    )
    for r in bundle.records:
        unit_suffix = "%" if r.measure_id == "INFLATION_RATE" else ""
        rel = f" [{r.release_status_display}]" if r.release_status_display != "unknown" else ""
        lines.append(
            f"- {r.geography} | {r.sector} | {r.period}{rel}: {r.value:.2f}{unit_suffix} (Source: {r.source_file}, ID: {r.observation_id})"
        )

    for cmp in bundle.comparisons:
        unit_lbl = "percentage points" if cmp.difference_unit == "percentage_points" else "index points"
        sign = "+" if cmp.difference > 0 else ""
        pct_note = f" ({sign}{cmp.percent_change:.2f}%)" if cmp.percent_change is not None else ""
        lines.append(
            f"- Change ({cmp.from_label} -> {cmp.to_label}): {sign}{cmp.difference:.2f} {unit_lbl}{pct_note}."
        )

    if bundle.partial_comparison and bundle.missing_targets:
        lines.append(
            f"Limitation: No observations are available in the dataset for: {', '.join(bundle.missing_targets)}."
        )

    return "\n".join(lines)
