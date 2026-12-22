"""Five role implementations for Layer C LangGraph workflow."""

from __future__ import annotations

import logging
import re
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.engine import Engine

from backend.evidence import (
    AnalyticalResult,
    EvidenceBundle,
    MeasureId,
    OperationType,
    QueryPlan,
    QuestionIntent,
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
    "delhi",
    "uttar pradesh",
    "west bengal",
    "rajasthan",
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
    r"\bdrove\b",
    r"\bexplain\s+why\b",
    r"\binfluence[sd]?\b",
    r"\baffect[sd]?\b",
    r"\bcontribute[sd]?\s+to\b",
    r"\bwhat\s+factors?\s+(?:might\s+)?explain\b",
]

FORECASTING_PATTERNS = [
    r"\bpredict\b",
    r"\bforecast(?:ing)?\b",
    r"\bproject(?:ed|ion)?\b",
    r"\bfuture\b",
    r"\bnext\s+(?:month|year|quarter)\b",
]

TIME_SERIES_ANALYTICAL_PATTERNS = [
    r"\blead\s+or\s+lag\b",
    r"\bleads?\b",
    r"\blags?\b",
    r"\bsubsequent\s+months?\b",
    r"\blater\s+months?\b",
    r"\bdelayed\s+effect\b",
    r"\bautocorrelation\b",
    r"\bstationarity\b",
    r"\bgranger\b",
]

RELATIONSHIP_PATTERNS = [
    r"\brelationship\b",
    r"\bassociat(?:e|ed|ion)\b",
    r"\bcorrelat(?:e|ed|ion)\b",
    r"\bregress(?:ion)?\b",
    r"\bstatistically\s+significant\b",
    r"\bstrongest\s+relationship\b",
    r"\bhelp\s+explain\b",
    r"\bexplain\s+changes\b",
    r"\bbehave\s+differently\b",
    r"\bco-?move\b",
]

EXTERNAL_DRIVER_PATTERNS = [
    r"\brepo\s+rate\b",
    r"\binterest\s+rate\b",
    r"\bweather\b",
    r"\brainfall\b",
    r"\bmonsoon\b",
    r"\bwages\b",
    r"\bmoney\s+supply\b",
    r"\bgdp\b",
    r"\bcrude\s+oil\b",
    r"\bexchange\s+rate\b",
]

HYBRID_WEB_PATTERNS = [
    r"\bsocioeconomic\b",
    r"\bmandi\b",
    r"\bapmc\b",
    r"\bpolicy\b",
    r"\bkseb\b",
    r"\btariff\b",
    r"\brbi\s+bulletin\b",
    r"\bsupply\s+factors?\b",
    r"\bregional\s+weather\b",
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


def classify_question_intent(
    lower_text: str,
    *,
    has_external_driver: bool = False,
    is_comparison: bool = False,
    is_trend: bool = False,
) -> QuestionIntent:
    """Classify a CPI question into one of the supported analytical/hybrid/retrieval intents."""
    is_hybrid = any(re.search(pat, lower_text) for pat in HYBRID_WEB_PATTERNS)
    if is_hybrid:
        return "HYBRID_SQL_PLUS_WEB"

    is_forecast = any(re.search(pat, lower_text) for pat in FORECASTING_PATTERNS)
    is_ts = any(re.search(pat, lower_text) for pat in TIME_SERIES_ANALYTICAL_PATTERNS)
    is_rel = any(re.search(pat, lower_text) for pat in RELATIONSHIP_PATTERNS)
    is_causal = any(re.search(pat, lower_text) for pat in CAUSAL_PATTERNS)

    if has_external_driver and (is_causal or is_rel or is_ts or is_forecast):
        return "UNSUPPORTED_ANALYSIS"
    if is_forecast:
        return "FORECASTING"
    if is_ts:
        return "TIME_SERIES_ANALYSIS"
    if is_causal:
        return "CAUSAL_INFERENCE"
    if is_rel:
        return "REGRESSION_OR_RELATIONSHIP"
    if is_comparison:
        return "COMPARISON"
    if is_trend:
        return "TREND_ANALYSIS"
    return "NORMAL_CPI_RETRIEVAL"


def _extract_hybrid_period_window(text: str, quarters: list[str]) -> tuple[Optional[str], Optional[str]]:
    """Parse period windows like 'May to October 2026' or 'Q3 2026' into YYYY-MM bounds."""
    month_pat = "|".join(sorted(MONTH_NAME_TO_NUM.keys(), key=len, reverse=True))
    m_range = re.search(
        rf"\b({month_pat})\s+(?:to|through|-|–)\s+({month_pat})\s+(\d{{4}})\b",
        text,
        flags=re.IGNORECASE,
    )
    if m_range:
        m1 = MONTH_NAME_TO_NUM[m_range.group(1).lower()]
        m2 = MONTH_NAME_TO_NUM[m_range.group(2).lower()]
        yr = int(m_range.group(3))
        if m1 <= m2:
            return f"{yr:04d}-{m1:02d}", f"{yr:04d}-{m2:02d}"

    yr_match = re.search(r"\b(20\d{2})\b", text)
    if quarters and yr_match:
        yr = int(yr_match.group(1))
        q_bounds = {"Q1": (1, 3), "Q2": (4, 6), "Q3": (7, 9), "Q4": (10, 12)}
        starts = [q_bounds[q][0] for q in quarters if q in q_bounds]
        ends = [q_bounds[q][1] for q in quarters if q in q_bounds]
        if starts and ends:
            return f"{yr:04d}-{min(starts):02d}", f"{yr:04d}-{max(ends):02d}"
    return None, None


def _extract_quarters(lower_text: str) -> list[str]:
    """Extract quarter tokens like 'Q1-Q3' or 'Q1, Q2, Q3' in order."""
    quarters: list[str] = []
    range_match = re.search(r"\b(q[1-4])\s*[-–to]+\s*(q[1-4])\b", lower_text)
    if range_match:
        start_q = int(range_match.group(1)[1])
        end_q = int(range_match.group(2)[1])
        if start_q <= end_q:
            quarters.extend([f"Q{i}" for i in range(start_q, end_q + 1)])
    for q in re.findall(r"\b(q[1-4])\b", lower_text):
        q_up = q.upper()
        if q_up not in quarters:
            quarters.append(q_up)
    return quarters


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
    has_ext_pattern = any(re.search(pat, lower) for pat in EXTERNAL_DRIVER_PATTERNS)
    is_core_excl = bool(re.search(r"\bcore\s+inflation\b|\bexcluding\s+food\b", lower))
    quarters = _extract_quarters(lower)
    is_quarterly_audit = bool(quarters and (re.search(r"\bdivision\s+code\b|\bversus\b|\bvs\.?\b", lower) or re.search(r"\bimput(?:ed|ation)\b", lower)))

    matched_unsup = _match_phrase_list(lower, UNSUPPORTED_CATEGORIES)
    raw_has_external = bool(has_ext_pattern or (matched_unsup and not is_core_excl and not is_quarterly_audit))

    # Geographies
    geo_matches: list[str] = []
    if re.search(r"\ball[\s-]+india\b|\bindia\b|\bnational(?:\s+level)?\b|\bnationwide\b|\bcountrywide\b", lower):
        geo_matches.append("All India")
    if re.search(r"\btamil[\s-]+nadu\b|\btn\b", lower):
        geo_matches.append("Tamil Nadu")
    if re.search(r"\bandhra[\s-]+pradesh\b", lower):
        geo_matches.append("Andhra Pradesh")
    if re.search(r"\bgujarat\b", lower):
        geo_matches.append("Gujarat")
    if re.search(r"\bjammu(?:\s+and|\s*&)?\s+kashmir\b", lower):
        geo_matches.append("Jammu And Kashmir")
    if re.search(r"\bkarnataka\b", lower):
        geo_matches.append("Karnataka")
    if re.search(r"\bkerala\b", lower):
        geo_matches.append("Kerala")
    unsupported_geo = _match_phrase_list(lower, UNSUPPORTED_STATES)
    geography = geo_matches[0] if len(geo_matches) == 1 else None
    if geography is None and unsupported_geo:
        geography = unsupported_geo.title()

    # Sectors (including domain synonyms villages->Rural, cities->Urban)
    sector_matches: list[str] = []
    sector_syn_map = [
        (r"\bcombined\b", "Combined"),
        (r"\brural\b|\bvillages\b", "Rural"),
        (r"\burban\b|\bcities\b", "Urban"),
    ]
    for pat, sec_label in sector_syn_map:
        if re.search(pat, lower) and sec_label not in sector_matches:
            sector_matches.append(sec_label)
    sector = sector_matches[0] if len(sector_matches) == 1 else None

    # Measures (check ambiguous 'cpi value' first, then explicit inflation/index/price surge)
    measure: Optional[MeasureId] = None
    ambiguous_terms: list[str] = []
    if re.search(r"\bcpi\s+value\b", lower):
        ambiguous_terms.append("cpi value")
    elif re.search(r"\binflation\b|\byoy\b|\byear-over-year\b|\bpercentage\b|\bprice\s+surge\b|\bprices\b", lower):
        measure = "INFLATION_RATE"
    elif re.search(r"\bindex(\s+value|\s+level|\s+number)?\b", lower):
        measure = "INDEX_VALUE"

    # Categories: check ambiguous phrases, aliases, official labels, then unsupported categories
    amb_phrases = [a.phrase.lower() for a in onto.ambiguous_phrases]
    cls_aliases = [a.phrase.lower() for a in onto.aliases if a.target_type == "classification"]
    cls_alias_map = {a.phrase.lower(): a.target_id for a in onto.aliases if a.target_type == "classification"}
    cls_labels = [c.official_label.lower() for c in onto.taxonomy.classifications]

    matched_amb = _match_phrase_list(lower, amb_phrases)
    matched_alias = _match_phrase_list(lower, cls_aliases)
    matched_label = _match_phrase_list(lower, cls_labels)

    # Periods & special Level-1 operation signals
    periods, bad_period = _extract_periods(text)
    period: Optional[str] = bad_period or (periods[0] if len(periods) == 1 else None)

    is_compare = bool(re.search(r"\bcompare\b|\bversus\b|\bvs\.?\b|\bbetween\b|\bdifference\b", lower))
    is_trend = bool(re.search(r"\btrend(?:ing)?\b|\bover time\b|\bmonthly\b|\bhistorical\b|\bjan(?:uary)?\s+(?:to|through)\s+oct", lower))
    is_metadata = bool(re.search(r"\bavailable\s+(periods|months|categories)\b|\bwhich\s+(months|periods|categories)\b", lower))

    top_n_match = re.search(r"\btop\s+(\d+)\s+states?\b", lower)
    is_state_vs_nat = bool(re.search(r"\bstates\s+where\b.*\bexceed(?:ed)?\b|\bstates\b.*\bexceeded\s+.*\ball\s+india\b", lower))
    is_div_spread = bool(re.search(r"\beach\s+division\b", lower) and len(sector_matches) >= 2)
    thresh_match = re.search(r"\b(above|greater\s+than|over|more\s+than|below|under|less\s+than)\s+(\d+(?:\.\d+)?)\s*%?", lower)
    is_item_thresh = bool(thresh_match and re.search(r"\bitems?\b|\bspecific\s+items\b", lower))
    is_hier_count = bool(re.search(r"\bhow\s+many\s+distinct\s+(?:sub[\s_-]*class(?:es)?|items?)\b|\bsub[\s_-]*classes\s+belong\s+to\s+each\b", lower))
    audit_imputation = bool(re.search(r"\bimput(?:ed|ation)\b", lower))
    explicit_codes = re.findall(r"(?:division\s+code\s*['\"]?|code\s*['\"]?)(\d{2}(?:\.\d+)*)['\"]?", lower)

    intent = classify_question_intent(
        lower,
        has_external_driver=raw_has_external,
        is_comparison=is_compare,
        is_trend=is_trend,
    )
    has_unsupported_driver = intent == "UNSUPPORTED_ANALYSIS"

    # Analytical questions override naive `between` comparisons (e.g., "relationship between X and Y")
    analytical_intent = intent in (
        "REGRESSION_OR_RELATIONSHIP",
        "TIME_SERIES_ANALYSIS",
        "CAUSAL_INFERENCE",
        "FORECASTING",
    )

    category: Optional[str] = None
    target_category: Optional[str] = None
    explanatory_categories: list[str] = []
    analytical_subtype: Optional[str] = None

    if analytical_intent:
        mentions_overall = bool(
            re.search(r"\boverall\b|\bgeneral\s+(?:cpi|inflation)\b|\bheadline\b|\bcpi\s+inflation\b", lower)
        )
        mentions_food_generic = bool(re.search(r"\bfood\s+(?:inflation|prices|cpi)\b|\bfood\s+and\s+beverages\b", lower))
        if re.search(r"\bstrongest\s+relationship\b|\bwhich\s+(?:cpi\s+)?category\b", lower):
            analytical_subtype = "strongest_category"
            target_category = "CPI_GENERAL"
            category = "CPI (General)"
        elif re.search(r"\bwhat\s+factors?\s+(?:might\s+)?explain\b", lower):
            analytical_subtype = "factor_attribution"
            target_category = "CPI_GENERAL"
            category = "CPI (General)"
        elif re.search(r"\brural\b", lower) and re.search(r"\burban\b", lower):
            analytical_subtype = "rural_vs_urban"
            target_category = "CPI_GENERAL"
            category = "Food and beverages" if mentions_food_generic else "CPI (General)"
        elif intent == "FORECASTING":
            analytical_subtype = "forecast"
            target_category = "CPI_GENERAL"
            category = "Food and beverages" if (mentions_food_generic and not mentions_overall) else "CPI (General)"
        elif re.search(r"\bwhy\s+did\b|\bexplain\s+why\b", lower) and period is not None:
            analytical_subtype = "single_period_why"
            category = "Food and beverages" if mentions_food_generic else "CPI (General)"
            explanatory_categories = ["01"] if mentions_food_generic else ["CPI_GENERAL"]
            target_category = "01" if mentions_food_generic else "CPI_GENERAL"
        else:
            analytical_subtype = "lead_lag" if intent == "TIME_SERIES_ANALYSIS" else "bivariate_regression"
            target_category = "CPI_GENERAL"
            non_gen_aliases = [
                a.phrase.lower()
                for a in onto.aliases
                if a.target_type == "classification" and a.target_id != "CPI_GENERAL" and a.phrase.lower() not in amb_phrases
            ]
            non_gen_labels = [
                c.official_label.lower()
                for c in onto.taxonomy.classifications
                if c.canonical_code != "CPI_GENERAL" and c.official_label.lower() not in amb_phrases
            ]
            x_alias = _match_phrase_list(lower, non_gen_aliases)
            x_label = _match_phrase_list(lower, non_gen_labels)
            if x_label and (not x_alias or len(x_label) >= len(x_alias)):
                category = x_label
            elif x_alias:
                category = x_alias
            elif mentions_food_generic or "food" in lower:
                category = "Food and beverages"
                explanatory_categories = ["01"]
            else:
                category = "CPI (General)"
    else:
        # Preserve original non-analytical category and measure rules (Note: plain 'prices' stays cautious for lookups)
        if not re.search(r"\binflation\b|\byoy\b|\byear-over-year\b|\bpercentage\b|\bprice\s+surge\b", lower) and measure == "INFLATION_RATE":
            measure = None
        if is_core_excl or is_hier_count or is_div_spread:
            category = "CPI (General)"
        elif is_quarterly_audit and explicit_codes:
            category = "Food and beverages" if "01" in explicit_codes else explicit_codes[0]
        else:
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
            elif re.search(r"\bcpi\b|\bconsumer price index\b|\bheadline\b", lower) and not matched_unsup:
                if "food" not in lower:
                    category = "CPI (General)"

    operation: OperationType = "SINGLE_LOOKUP"
    comparison_periods: list[str] = []
    comparison_geographies: list[str] = []
    comparison_sectors: list[str] = []
    comparison_categories: list[str] = []
    start_period: Optional[str] = None
    end_period: Optional[str] = None
    threshold_value: Optional[float] = None
    threshold_op: Optional[Literal["gt", "gte", "lt", "lte"]] = None
    target_hierarchy_level: Optional[str] = None
    top_n: Optional[int] = None

    # Multi-category detection for non-analytical lookups (e.g., "veggies and pulses")
    if not analytical_intent and not is_core_excl and not is_quarterly_audit and not is_div_spread and not is_hier_count:
        non_gen_codes_found: list[str] = []
        for phrase in sorted(cls_aliases, key=len, reverse=True):
            code = cls_alias_map[phrase]
            if code in ("CPI_GENERAL", "01"):
                continue
            if re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", lower):
                if code not in non_gen_codes_found:
                    non_gen_codes_found.append(code)
        if len(non_gen_codes_found) >= 2:
            comparison_categories = non_gen_codes_found

    if analytical_intent:
        if analytical_subtype in ("strongest_category", "factor_attribution"):
            operation = "CATEGORY_ASSOCIATION_SCAN"
        elif analytical_subtype == "rural_vs_urban":
            operation = "SECTOR_BEHAVIOR_COMPARISON"
            comparison_sectors = ["RURAL", "URBAN"]
            sector = None
        elif intent == "FORECASTING":
            operation = "FORECAST_CHECK"
        elif intent == "TIME_SERIES_ANALYSIS":
            operation = "TIME_SERIES_ANALYSIS"
        elif intent == "CAUSAL_INFERENCE":
            operation = "CAUSAL_ANALYSIS"
        else:
            operation = "RELATIONSHIP_ANALYSIS"
        if len(periods) >= 2:
            start_period, end_period = min(periods), max(periods)
            period = None
    elif is_core_excl:
        operation = "CORE_EXCLUSION"
        measure = measure or "INFLATION_RATE"
        sector = sector or "Combined"
    elif top_n_match:
        operation = "TOP_N_STATES"
        top_n = int(top_n_match.group(1))
        geography = None
        sector = sector or "Combined"
        measure = measure or "INFLATION_RATE"
    elif is_state_vs_nat:
        operation = "STATE_VS_NATIONAL"
        geography = None
        measure = measure or "INDEX_VALUE"
    elif is_div_spread:
        operation = "DIVISION_SECTOR_SPREAD"
        geography = geography or "All India"
        sector = None
        comparison_sectors = ["URBAN", "RURAL"]
        measure = measure or "INFLATION_RATE"
    elif is_hier_count:
        operation = "HIERARCHY_COUNT"
        target_hierarchy_level = "sub_class" if "sub" in lower else "item"
        geography = geography or "All India"
        sector = sector or "Combined"
        measure = measure or "INDEX_VALUE"
    elif is_quarterly_audit:
        operation = "QUARTERLY_COMPARISON"
        geography = geography or "All India"
        sector = sector or "Combined"
        measure = measure or "INFLATION_RATE"
    elif intent == "HYBRID_SQL_PLUS_WEB":
        operation = "HYBRID_SQL_WEB"
        measure = measure or "INFLATION_RATE"
        sector = sector or "Combined"
        all_geos: list[str] = ["_".join(g.upper().split()) for g in geo_matches]
        for st in UNSUPPORTED_STATES:
            if re.search(rf"(?<![a-z0-9]){re.escape(st)}(?![a-z0-9])", lower):
                st_code = "_".join(st.upper().split())
                if st_code not in all_geos:
                    all_geos.append(st_code)
        comparison_geographies = all_geos or ["ALL_INDIA"]
        if not comparison_categories:
            if matched_unsup:
                comparison_categories = [matched_unsup.upper()]
            elif category:
                comparison_categories = [cls_alias_map.get(category, category)]
        win_start, win_end = _extract_hybrid_period_window(text, quarters)
        if win_start and win_end:
            start_period, end_period = win_start, win_end
            period = None
    elif is_item_thresh and thresh_match:
        operation = "THRESHOLD_FILTER"
        op_word = thresh_match.group(1).lower()
        threshold_value = float(thresh_match.group(2))
        threshold_op = "lt" if any(w in op_word for w in ("below", "under", "less")) else "gt"
        target_hierarchy_level = "item"
        if geography is None and sector in ("Urban", "Rural"):
            geography = "All India"
    elif len(comparison_categories) >= 2:
        operation = "CATEGORY_COMPARISON"
        if geography is None and sector in ("Urban", "Rural"):
            geography = "All India"
    elif is_metadata:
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
        comparison_categories=comparison_categories,
        start_period=start_period,
        end_period=end_period,
        is_causal_question=is_causal,
        question_intent=intent,
        target_category=target_category,
        explanatory_categories=explanatory_categories,
        analytical_subtype=analytical_subtype,
        has_unsupported_external_driver=has_unsupported_driver,
        threshold_value=threshold_value,
        threshold_op=threshold_op,
        target_hierarchy_level=target_hierarchy_level,
        top_n=top_n,
        quarters=quarters,
        audit_imputation=audit_imputation,
        classification_codes_filter=explicit_codes,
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
        question_intent=det.question_intent,
        target_category=det.target_category,
        explanatory_categories=det.explanatory_categories,
        analytical_subtype=det.analytical_subtype,
        has_unsupported_external_driver=det.has_unsupported_external_driver,
        threshold_value=det.threshold_value,
        threshold_op=det.threshold_op,
        target_hierarchy_level=det.target_hierarchy_level,
        top_n=det.top_n,
        quarters=det.quarters,
        audit_imputation=det.audit_imputation,
        classification_codes_filter=det.classification_codes_filter,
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


def _format_analytical_answer(question: str, analysis: AnalyticalResult) -> str:
    """Format statistical and causal feasibility responses using Section 7 structure."""
    lines: list[str] = [
        f"**Question:** {question}",
        "",
        "**Finding**",
        analysis.finding,
        "",
        "**Analysis**",
        f"- Method used: {analysis.method_used}",
        f"- Observations analysed: {analysis.observations_analyzed}",
    ]
    if analysis.period_range:
        scope = ", ".join(p for p in [analysis.geography, analysis.sector] if p)
        period_line = f"- Period: {analysis.period_range}" + (f" ({scope})" if scope else "")
        lines.append(period_line)
    if analysis.relationship_summary:
        lines.append(f"- Relationship: {analysis.relationship_summary}")
    if analysis.significance_summary:
        lines.append(f"- Statistical significance: {analysis.significance_summary}")

    if analysis.category_rankings:
        top_preview = "; ".join(
            f"{item.category_label} (r = {item.pearson_r:.2f}, R-squared = {item.r_squared:.2f})"
            for item in analysis.category_rankings[:5]
        )
        lines.append(f"- Top associated categories: {top_preview}")

    lines.extend(["", "**Interpretation**", analysis.interpretation, "", "**Limitations**"])
    for lim in analysis.limitations:
        lines.append(f"- {lim}")
    if analysis.required_data and not analysis.feasibility.feasible_for_statistics:
        lines.append(f"- Data needed: {'; '.join(analysis.required_data[:3])}")

    lines.extend(["", "**Conclusion**", analysis.conclusion])
    return "\n".join(lines)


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

    if bundle is not None and bundle.hybrid_web is not None:
        hw = bundle.hybrid_web
        lines = [f"**Question:** {requirements.raw_question}", ""]
        lines.append("**Official CPI Database Metrics (SQL)**")
        if bundle.records:
            by_geo: dict[str, list[float]] = {}
            for r in bundle.records:
                if r.value is not None:
                    by_geo.setdefault(r.geography, []).append(float(r.value))
            if len(bundle.records) > 10:
                geo_bits = [
                    f"{g}: {len(vs)} obs (avg {sum(vs)/len(vs):.2f}%, range {min(vs):.2f}% to {max(vs):.2f}%)"
                    for g, vs in by_geo.items()
                ]
                lines.append(f"- Summary across {len(bundle.records)} SQL records: " + "; ".join(geo_bits))
            for r in bundle.records[:10]:
                u_sfx = "%" if r.measure_id == "INFLATION_RATE" else ""
                rel = f" [{r.release_status_display}]" if r.release_status_display != "unknown" else ""
                lines.append(
                    f"- {r.geography} | {r.sector} | {r.category} ({r.period}){rel}: {r.value:.2f}{u_sfx} "
                    f"(Source: {r.source_file}, ID: {r.observation_id})"
                )
        for note in hw.missing_sql_notes:
            lines.append(f"- Coverage note: {note}")

        lines.extend(["", "**External Policy & Supply Context (Web Retrieval)**"])
        if hw.validated_sources:
            for src in hw.validated_sources:
                dt = src.extracted_date or "date unspecified"
                lines.append(f"- [{src.credibility_tier} | {dt}] {src.title} ({src.domain}) — {src.url}")
        elif not hw.web_available:
            lines.append(f"- {hw.web_error or 'External web search is unavailable offline; no external sources fabricated.'}")
        else:
            lines.append("- No verified, in-period external sources were returned.")

        lines.extend(["", "**Causal Reasoning Guardrail**", hw.causal_disclaimer])
        return "\n".join(lines)

    if bundle is not None and bundle.analysis is not None and status in (
        SystemStatus.VALID,
        SystemStatus.UNSUPPORTED_REQUEST,
    ):
        return _format_analytical_answer(requirements.raw_question, bundle.analysis)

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
        if plan.operation == "CORE_EXCLUSION":
            return (
                "Core CPI inflation (excluding Food and Fuel divisions) cannot be computed from the supplied dataset. "
                "Official MoSPI Base 2024 Annexure V Combined weights are loaded (Food and beverages 01: 36.753%, "
                "Housing, water, electricity, gas and other fuels 04: 17.665%, remaining 10 Core divisions: 45.581%), "
                "but aggregate index/inflation observations for Division 04 and non-food Divisions 02–12 are absent "
                "in PostgreSQL (Divisions 02–04 and 06–11 only contain item-level rows without item weights, and Divisions 05 & 12 are absent)."
            )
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

    # Specialized structured answers (Level-1 SQL queries & metadata counts)
    if bundle.metadata_result is not None:
        if "periods" in bundle.metadata_result:
            periods = [p["period_code"] for p in bundle.metadata_result["periods"]]
            return f"Available CPI periods for this selection ({len(periods)}): {', '.join(periods)}."
        if "categories" in bundle.metadata_result:
            cats = bundle.metadata_result["categories"]
            preview = ", ".join(f"{c['official_label']} ({c['canonical_code']})" for c in cats[:10])
            suffix = f" (and {len(cats) - 10} more)" if len(cats) > 10 else ""
            return f"Available CPI categories ({len(cats)}): {preview}{suffix}."
        if "hierarchy_counts" in bundle.metadata_result:
            hc = bundle.metadata_result["hierarchy_counts"]
            divs = hc.get("divisions", [])
            total_sc = sum(d["distinct_count"] for d in divs)
            lines = [
                f"Distinct {hc.get('count_level', 'sub_class')} counts across {len(divs)} COICOP Divisions (Base Year {hc.get('base_year', 2024)}, {hc.get('series', 'Current')}, {total_sc} total):"
            ]
            for d in divs:
                lines.append(f"- {d['division']}: {d['distinct_count']} distinct {d['count_level']}es")
            return "\n".join(lines)
        if "division_spreads" in bundle.metadata_result:
            spreads = bundle.metadata_result["division_spreads"]
            lines = ["Urban vs. Rural CPI inflation spread across all available COICOP Divisions (All India, Base 2024):"]
            for s in spreads:
                rv, uv, diff = s.get("rural_value"), s.get("urban_value"), s.get("urban_minus_rural")
                uv_str = f"{uv:.2f}%" if uv is not None else "N/A"
                rv_str = f"{rv:.2f}%" if rv is not None else "N/A"
                diff_str = f"{diff:+.2f} pp" if diff is not None else "N/A"
                w_note = ""
                if s.get("urban_weight_pct") is not None and s.get("rural_weight_pct") is not None:
                    w_note = f" [Weights: Urban {s['urban_weight_pct']:.3f}%, Rural {s['rural_weight_pct']:.3f}%]"
                basis_tag = " [item avg]" if s.get("basis") == "item_series_average" else ""
                lines.append(
                    f"- {s['division']} ({s['classification_code']}): Urban {uv_str} vs. Rural {rv_str} (Urban - Rural = {diff_str}){w_note}{basis_tag}"
                )
            return "\n".join(lines)
        if "threshold_summary" in bundle.metadata_result:
            ts = bundle.metadata_result["threshold_summary"]
            op_sym = ">" if ts.get("threshold_op") == "gt" else "<"
            lines = [
                f"Found {ts.get('count', 0)} specific {ts.get('hierarchy_level', 'item')}(s) with value {op_sym} {ts.get('threshold_value')}%:"
            ]
            for r in bundle.records:
                rel = f" [{r.release_status_display}]" if r.release_status_display != "unknown" else ""
                lines.append(f"- {r.category} ({r.classification_code}): {r.value:.2f}%{rel} (ID: {r.observation_id})")
            return "\n".join(lines)
        if "top_states" in bundle.metadata_result:
            meta = bundle.metadata_result["top_states"]
            rankings = meta.get("rankings", [])
            req_n = meta.get("requested_top_n", 5)
            lines = [f"Top {min(req_n, len(rankings))} States (excluding All India, Base Year 2024):"]
            for r_item in rankings:
                lines.append(
                    f"{r_item['rank']}. {r_item['geography']} ({r_item['sector']}, {r_item['period']}): "
                    f"{r_item['value']:.2f}% [{r_item['series_basis']}]"
                )
            return "\n".join(lines)
        if "benchmark_comparison" in bundle.metadata_result:
            bc = bundle.metadata_result["benchmark_comparison"]
            exceeding = bc.get("exceeding_states", [])
            all_st = bc.get("all_state_comparisons", [])
            lines = [
                f"All India Rural Food and beverages benchmark = {bc['benchmark_value']:.2f} ({bc.get('unit', '')}).",
                f"States exceeding All India Rural benchmark ({len(exceeding)}): {', '.join(exceeding) if exceeding else 'None'}.",
            ]
            for st in all_st:
                status_tag = "Exceeds" if st["exceeds_benchmark"] else "Below benchmark"
                lines.append(
                    f"- {st['geography']} ({st['sector']}, {st['period']}): {st['value']:.2f} "
                    f"({st['diff_vs_benchmark']:+.2f} vs All India, {status_tag}) [{st['basis']}]"
                )
            return "\n".join(lines)
        if "quarterly_summary" in bundle.metadata_result:
            qs = bundle.metadata_result["quarterly_summary"]
            lines = [f"Quarterly CPI Inflation Summary ({qs.get('year', 2026)}) and Imputation Audit:"]
            has_weighted = False
            for qrow in qs.get("rows", []):
                contrib_note = ""
                if qrow.get("weighted_contribution_pp") is not None:
                    has_weighted = True
                    share_txt = (
                        f", {qrow['share_of_headline_pct']:.1f}% share of headline CPI"
                        if qrow.get("share_of_headline_pct") is not None
                        else ""
                    )
                    contrib_note = (
                        f" | Base-2024 weight: {qrow['official_weight_pct']:.3f}%, "
                        f"weighted accounting contribution: {qrow['weighted_contribution_pp']:.2f} pp{share_txt}"
                    )
                lines.append(
                    f"- {qrow['category']} ({qrow['classification_code']}) | {qrow['quarter']} {qrow['year']} "
                    f"(avg of {qrow['months_count']} months): {qrow['average_value']:.2f}%{contrib_note} | Imputed flags: {qrow['imputed_count']}"
                )
            lines.append(
                f"Imputation audit: {qs.get('imputed_records_in_slice', 0)} of {qs.get('total_records', 0)} retrieved records were flagged as imputed ('Y')."
            )
            if has_weighted:
                lines.append(
                    "Note: Weighted contribution reflects arithmetic index basket accounting under official Base 2024 Annexure V weights."
                )
            return "\n".join(lines)
        if "core_exclusion" in bundle.metadata_result:
            ce = bundle.metadata_result["core_exclusion"]
            w_core = ce.get("weighted_core_average") or ce.get("unweighted_core_average")
            lines = [
                f"Core CPI inflation (excluding Food '01' and Housing/Fuel '04') across {ce.get('divisions_count', 0)} Core divisions = {w_core:.2f}% "
                f"(Base-2024 Annexure V weighted across {ce.get('covered_weight_pct', 0):.3f}% basket weight)."
            ]
            if ce.get("headline_value") is not None:
                lines.append(f"- Headline CPI (General) comparison: {ce['headline_value']:.2f}%")
            for drow in ce.get("division_breakdown", []):
                w_txt = f" | Weight: {drow['weight_pct']:.3f}%" if drow.get("weight_pct") is not None else ""
                lines.append(f"- {drow['division']} ({drow['division_code']}): {drow['value']:.2f}%{w_txt}")
            return "\n".join(lines)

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
