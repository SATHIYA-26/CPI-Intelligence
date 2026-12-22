"""Layer C deterministic query planner: maps SemanticContext + QuestionRequirements to a typed QueryPlan."""

from __future__ import annotations

from typing import Optional

from backend.evidence import QueryPlan, QuestionRequirements
from backend.semantic import SemanticContext, normalize_period_term


ANALYTICAL_INTENTS = {
    "REGRESSION_OR_RELATIONSHIP",
    "TIME_SERIES_ANALYSIS",
    "CAUSAL_INFERENCE",
    "FORECASTING",
}


def _build_analytical_query_plan(
    requirements: QuestionRequirements,
    semantic: SemanticContext,
) -> QueryPlan:
    """Build a typed analytical QueryPlan for regression, time-series, causal feasibility, or forecasting."""
    if semantic.semantic_status == "UNSUPPORTED_CONCEPT":
        return QueryPlan(
            operation=requirements.operation,
            measure_id=semantic.measure_id,
            plan_status="UNSUPPORTED_REQUEST",
            rejection_reason="; ".join(semantic.warnings) or "Unsupported concept or invalid period.",
        )

    if semantic.semantic_status == "AMBIGUOUS_CONCEPT":
        options: list[str] = []
        for cand in semantic.classification_candidates:
            options.append(f"{cand['official_label']} ({cand['canonical_code']})")
        if not options and semantic.measure_candidates:
            options = list(semantic.measure_candidates)
        return QueryPlan(
            operation=requirements.operation,
            measure_id=semantic.measure_id,
            requires_clarification=True,
            clarification_reason=" ".join(semantic.clarification_prompts) or "Please clarify the ambiguous term.",
            clarification_options=options,
            plan_status="NEEDS_CLARIFICATION",
        )

    geo_code = semantic.geography_id or "ALL_INDIA"
    measure_id = semantic.measure_id or requirements.measure or "INFLATION_RATE"
    sector_code = semantic.sector_id or "COMBINED"

    start_p, start_err = normalize_period_term(requirements.start_period)
    end_p, end_err = normalize_period_term(requirements.end_period)
    if start_err or end_err:
        return QueryPlan(
            operation=requirements.operation,
            measure_id=measure_id,
            plan_status="UNSUPPORTED_REQUEST",
            rejection_reason=start_err or end_err,
        )

    if requirements.operation == "SECTOR_BEHAVIOR_COMPARISON":
        target_cls = semantic.classification_id or requirements.target_category or "CPI_GENERAL"
        return QueryPlan(
            function_name="get_paired_cpi_series",
            operation="SECTOR_BEHAVIOR_COMPARISON",
            measure_id=measure_id,
            filters={
                "geography_code": geo_code,
                "classification_codes": [target_cls],
                "sector_codes": ["RURAL", "URBAN"],
                "measure_id": measure_id,
                "start_period": start_p,
                "end_period": end_p,
            },
            plan_status="READY",
        )

    if requirements.operation == "CATEGORY_ASSOCIATION_SCAN":
        return QueryPlan(
            function_name="get_category_panel_series",
            operation="CATEGORY_ASSOCIATION_SCAN",
            measure_id=measure_id,
            filters={
                "geography_code": geo_code,
                "sector_code": sector_code,
                "measure_id": measure_id,
                "hierarchy_levels": ["headline", "division", "group", "class"],
                "start_period": start_p,
                "end_period": end_p,
            },
            plan_status="READY",
        )

    if requirements.operation == "FORECAST_CHECK":
        target_cls = semantic.classification_id or requirements.target_category or "CPI_GENERAL"
        return QueryPlan(
            function_name="get_paired_cpi_series",
            operation="FORECAST_CHECK",
            measure_id=measure_id,
            filters={
                "geography_code": geo_code,
                "classification_codes": [target_cls],
                "sector_codes": [sector_code],
                "measure_id": measure_id,
                "start_period": start_p,
                "end_period": end_p,
            },
            plan_status="READY",
        )

    # Paired regression / time-series lag / causal feasibility between explanatory and target CPI series
    cls_codes: list[str] = []
    for code in requirements.explanatory_categories:
        if code and code not in cls_codes:
            cls_codes.append(code)
    if semantic.classification_id and semantic.classification_id not in cls_codes:
        cls_codes.append(semantic.classification_id)
    target_cls = requirements.target_category or "CPI_GENERAL"
    if target_cls not in cls_codes:
        cls_codes.append(target_cls)

    if len(cls_codes) == 1 and cls_codes[0] == "01":
        # Single-series food why/driver inspection: include top-level Food groups as context
        cls_codes = ["01", "01.1", "01.2", "01.3"]
    elif len(cls_codes) == 1 and cls_codes[0] == "CPI_GENERAL":
        # General inflation factors/relationship fallback: include Food & beverages division
        cls_codes = ["01", "CPI_GENERAL"]

    return QueryPlan(
        function_name="get_paired_cpi_series",
        operation=requirements.operation,
        measure_id=measure_id,
        filters={
            "geography_code": geo_code,
            "classification_codes": cls_codes,
            "sector_codes": [sector_code],
            "measure_id": measure_id,
            "start_period": start_p,
            "end_period": end_p,
        },
        plan_status="READY",
    )


def build_query_plan(
    requirements: QuestionRequirements,
    semantic: SemanticContext,
) -> QueryPlan:
    """Construct and validate a deterministic QueryPlan using only approved retrieval functions."""
    # 1. Unsupported external drivers or legacy causal guardrails
    if requirements.has_unsupported_external_driver or requirements.question_intent == "UNSUPPORTED_ANALYSIS" or (
        requirements.is_causal_question and requirements.question_intent == "NORMAL_CPI_RETRIEVAL"
    ):
        return QueryPlan(
            operation=requirements.operation,
            measure_id=semantic.measure_id,
            plan_status="UNSUPPORTED_REQUEST",
            rejection_reason=(
                "CPI observations alone cannot establish economic causation or evaluate external drivers "
                "not present in the dataset. I can show CPI trends or category movements, but not prove external causal drivers."
            ),
        )

    # 1b. Route analytical / relationship / time-series / causal feasibility / forecasting questions
    if requirements.question_intent in ANALYTICAL_INTENTS:
        return _build_analytical_query_plan(requirements, semantic)

    # 1c. Route Hybrid SQL + Web queries BEFORE rejecting missing regional/division concepts
    if requirements.operation == "HYBRID_SQL_WEB":
        geos = requirements.comparison_geographies or ([semantic.geography_id] if semantic.geography_id else ["ALL_INDIA"])
        raw_cats = requirements.comparison_categories or ([semantic.classification_id] if semantic.classification_id else ["01"])
        mapped_cats = [
            "04.5" if c.upper() in ("FUEL", "FUEL AND LIGHT", "ELECTRICITY") else c
            for c in raw_cats
        ]
        return QueryPlan(
            function_name="get_paired_cpi_series",
            operation="HYBRID_SQL_WEB",
            measure_id=requirements.measure or semantic.measure_id or "INFLATION_RATE",
            filters={
                "geography_codes": geos,
                "classification_codes": mapped_cats,
                "sector_codes": [semantic.sector_id or "COMBINED"],
                "measure_id": requirements.measure or semantic.measure_id or "INFLATION_RATE",
                "start_period": requirements.start_period,
                "end_period": requirements.end_period,
                "allow_prefix_fallback": True,
            },
            plan_status="READY",
        )

    if semantic.semantic_status == "UNSUPPORTED_CONCEPT":
        return QueryPlan(
            operation=requirements.operation,
            measure_id=semantic.measure_id,
            plan_status="UNSUPPORTED_REQUEST",
            rejection_reason="; ".join(semantic.warnings) or "Unsupported concept or invalid period.",
        )

    if semantic.semantic_status == "AMBIGUOUS_CONCEPT":
        options: list[str] = []
        for cand in semantic.classification_candidates:
            options.append(f"{cand['official_label']} ({cand['canonical_code']})")
        if not options and semantic.measure_candidates:
            options = list(semantic.measure_candidates)
        return QueryPlan(
            operation=requirements.operation,
            measure_id=semantic.measure_id,
            requires_clarification=True,
            clarification_reason=" ".join(semantic.clarification_prompts) or "Please clarify the ambiguous term.",
            clarification_options=options,
            plan_status="NEEDS_CLARIFICATION",
        )

    # 2. Metadata discovery operations
    if requirements.operation == "METADATA_LOOKUP":
        if requirements.period is None and not requirements.category:
            return QueryPlan(
                function_name="get_available_periods",
                operation="METADATA_LOOKUP",
                filters={
                    "geography_code": semantic.geography_id,
                    "sector_code": semantic.sector_id,
                    "classification_code": semantic.classification_id,
                },
                plan_status="READY",
            )
        return QueryPlan(
            function_name="get_available_categories",
            operation="METADATA_LOOKUP",
            filters={
                "geography_code": semantic.geography_id,
                "sector_code": semantic.sector_id,
            },
            plan_status="READY",
        )

    # 3. Validate measure alignment (Rule 1 / Case K)
    measure_id = semantic.measure_id or requirements.measure
    if requirements.measure and semantic.measure_id and requirements.measure != semantic.measure_id:
        return QueryPlan(
            operation=requirements.operation,
            measure_id=semantic.measure_id,
            plan_status="INVALID_PLAN",
            rejection_reason=f"Measure mismatch: {requirements.measure} vs {semantic.measure_id}.",
        )

    # 3b. Specialized Level-1 structured SQL operations
    if requirements.operation == "HIERARCHY_COUNT":
        return QueryPlan(
            function_name="get_hierarchy_counts",
            operation="HIERARCHY_COUNT",
            measure_id=measure_id or "INDEX_VALUE",
            filters={
                "count_level": requirements.target_hierarchy_level or "sub_class",
                "base_year": 2024,
                "series": "Current",
            },
            plan_status="READY",
        )

    if requirements.operation == "CORE_EXCLUSION":
        if not semantic.period_id:
            return QueryPlan(
                operation="CORE_EXCLUSION",
                measure_id=measure_id or "INFLATION_RATE",
                requires_clarification=True,
                clarification_reason="Which month and year would you like for Core CPI (e.g., September 2026)?",
                plan_status="NEEDS_CLARIFICATION",
            )
        return QueryPlan(
            function_name="get_core_exclusion_inflation",
            operation="CORE_EXCLUSION",
            measure_id=measure_id or "INFLATION_RATE",
            filters={
                "geography_code": semantic.geography_id or "ALL_INDIA",
                "sector_code": semantic.sector_id or "COMBINED",
                "period_code": semantic.period_id,
                "measure_id": measure_id or "INFLATION_RATE",
            },
            plan_status="READY",
        )

    if requirements.operation == "DIVISION_SECTOR_SPREAD":
        if not semantic.period_id:
            return QueryPlan(
                operation="DIVISION_SECTOR_SPREAD",
                measure_id=measure_id or "INFLATION_RATE",
                requires_clarification=True,
                clarification_reason="Which month and year would you like (e.g., September 2026)?",
                plan_status="NEEDS_CLARIFICATION",
            )
        return QueryPlan(
            function_name="get_division_sector_spread",
            operation="DIVISION_SECTOR_SPREAD",
            measure_id=measure_id or "INFLATION_RATE",
            filters={
                "geography_code": semantic.geography_id or "ALL_INDIA",
                "period_code": semantic.period_id,
                "measure_id": measure_id or "INFLATION_RATE",
            },
            plan_status="READY",
        )

    if requirements.operation == "TOP_N_STATES":
        if not semantic.period_id:
            return QueryPlan(
                operation="TOP_N_STATES",
                measure_id=measure_id or "INFLATION_RATE",
                requires_clarification=True,
                clarification_reason="Which month and year would you like (e.g., September 2026)?",
                plan_status="NEEDS_CLARIFICATION",
            )
        return QueryPlan(
            function_name="get_top_states",
            operation="TOP_N_STATES",
            measure_id=measure_id or "INFLATION_RATE",
            filters={
                "classification_code": semantic.classification_id or "CPI_GENERAL",
                "sector_code": semantic.sector_id or "COMBINED",
                "period_code": semantic.period_id,
                "measure_id": measure_id or "INFLATION_RATE",
                "top_n": requirements.top_n or 5,
            },
            plan_status="READY",
        )

    if requirements.operation == "STATE_VS_NATIONAL":
        if not semantic.period_id:
            return QueryPlan(
                operation="STATE_VS_NATIONAL",
                measure_id=measure_id or "INDEX_VALUE",
                requires_clarification=True,
                clarification_reason="Which month and year would you like (e.g., August 2026)?",
                plan_status="NEEDS_CLARIFICATION",
            )
        return QueryPlan(
            function_name="get_states_exceeding_benchmark",
            operation="STATE_VS_NATIONAL",
            measure_id=measure_id or "INDEX_VALUE",
            filters={
                "classification_code": semantic.classification_id or "01",
                "sector_code": semantic.sector_id or "RURAL",
                "period_code": semantic.period_id,
                "measure_id": measure_id or "INDEX_VALUE",
            },
            plan_status="READY",
        )

    if requirements.operation == "THRESHOLD_FILTER":
        if not semantic.period_id:
            return QueryPlan(
                operation="THRESHOLD_FILTER",
                measure_id=measure_id or "INFLATION_RATE",
                requires_clarification=True,
                clarification_reason="Which month and year would you like (e.g., July 2026)?",
                plan_status="NEEDS_CLARIFICATION",
            )
        return QueryPlan(
            function_name="get_items_by_threshold",
            operation="THRESHOLD_FILTER",
            measure_id=measure_id or "INFLATION_RATE",
            filters={
                "geography_code": semantic.geography_id or "ALL_INDIA",
                "sector_code": semantic.sector_id or "URBAN",
                "period_code": semantic.period_id,
                "measure_id": measure_id or "INFLATION_RATE",
                "threshold_value": requirements.threshold_value if requirements.threshold_value is not None else 10.0,
                "threshold_op": requirements.threshold_op or "gt",
                "division_code_prefix": semantic.classification_id or "01",
                "hierarchy_level": requirements.target_hierarchy_level or "item",
            },
            plan_status="READY",
        )

    if requirements.operation == "QUARTERLY_COMPARISON":
        codes = requirements.classification_codes_filter or (
            [semantic.classification_id] if semantic.classification_id else ["01"]
        )
        return QueryPlan(
            function_name="get_quarterly_and_imputation_summary",
            operation="QUARTERLY_COMPARISON",
            measure_id=measure_id or "INFLATION_RATE",
            filters={
                "geography_code": semantic.geography_id or "ALL_INDIA",
                "sector_code": semantic.sector_id or "COMBINED",
                "classification_codes": codes,
                "year": 2026,
                "quarters": requirements.quarters or ["Q1", "Q2", "Q3"],
                "measure_id": measure_id or "INFLATION_RATE",
            },
            plan_status="READY",
        )

    # 4. Require essential dimensions before executing numerical lookups
    missing_prompts: list[str] = []
    options: list[str] = []

    if not semantic.geography_id and requirements.operation not in ("GEOGRAPHY_COMPARISON", "TOP_N_STATES", "STATE_VS_NATIONAL"):
        missing_prompts.append("Which geography would you like to check — All India or Tamil Nadu?")
        options = ["All India", "Tamil Nadu"]
    if not semantic.classification_id and not requirements.comparison_categories:
        missing_prompts.append("Which CPI category would you like (e.g., CPI (General) or Food and beverages)?")
    if not measure_id:
        missing_prompts.append("Do you want the CPI index value (Base 2024=100) or the inflation rate (%)?")
        if not options:
            options = ["CPI Inflation Rate (%)", "CPI Index Value (2024=100)"]

    # Check period requirements per operation type
    if requirements.operation in ("SINGLE_LOOKUP", "GEOGRAPHY_COMPARISON", "SECTOR_COMPARISON", "CATEGORY_COMPARISON"):
        if not semantic.period_id:
            missing_prompts.append("Which month and year would you like (e.g., October 2026)?")

    if missing_prompts:
        return QueryPlan(
            operation=requirements.operation,
            measure_id=measure_id,
            requires_clarification=True,
            clarification_reason=" ".join(missing_prompts),
            clarification_options=options,
            plan_status="NEEDS_CLARIFICATION",
        )

    # 5. Sector clarification when multiple valid sectors exist and sector was omitted
    sector_id: Optional[str] = semantic.sector_id
    if sector_id is None and requirements.operation != "SECTOR_COMPARISON":
        if len(semantic.sector_candidates) > 1:
            readable = [s.title() for s in semantic.sector_candidates]
            return QueryPlan(
                operation=requirements.operation,
                measure_id=measure_id,
                requires_clarification=True,
                clarification_reason=f"Which sector would you like — {', '.join(readable)}?",
                clarification_options=readable,
                plan_status="NEEDS_CLARIFICATION",
            )
        if len(semantic.sector_candidates) == 1:
            # Tamil Nadu only has Combined in the dataset; select it transparently only when unique
            sector_id = semantic.sector_candidates[0]

    # 6. Route to exact approved retrieval function
    if requirements.operation == "SINGLE_LOOKUP":
        return QueryPlan(
            function_name="get_cpi_observation",
            operation="SINGLE_LOOKUP",
            measure_id=measure_id,
            filters={
                "geography_code": semantic.geography_id,
                "classification_code": semantic.classification_id,
                "period_code": semantic.period_id,
                "sector_code": sector_id,
                "measure_id": measure_id,
            },
            plan_status="READY",
        )

    if requirements.operation in ("TREND_RETRIEVAL", "HISTORICAL_LOOKUP"):
        fn_name = "get_cpi_trend" if requirements.operation == "TREND_RETRIEVAL" else "get_historical_cpi"
        start_p, start_err = normalize_period_term(requirements.start_period)
        end_p, end_err = normalize_period_term(requirements.end_period)
        if start_err or end_err:
            return QueryPlan(
                operation=requirements.operation,
                measure_id=measure_id,
                plan_status="UNSUPPORTED_REQUEST",
                rejection_reason=start_err or end_err,
            )
        return QueryPlan(
            function_name=fn_name,
            operation=requirements.operation,
            measure_id=measure_id,
            filters={
                "geography_code": semantic.geography_id,
                "classification_code": semantic.classification_id,
                "sector_code": sector_id or "COMBINED",
                "measure_id": measure_id,
                "start_period": start_p,
                "end_period": end_p,
            },
            plan_status="READY",
        )

    if requirements.operation == "PERIOD_COMPARISON":
        normalized_periods: list[str] = []
        for p_raw in requirements.comparison_periods:
            p_norm, p_err = normalize_period_term(p_raw)
            if p_err or not p_norm:
                return QueryPlan(
                    operation="PERIOD_COMPARISON",
                    measure_id=measure_id,
                    plan_status="UNSUPPORTED_REQUEST",
                    rejection_reason=p_err or f"Invalid comparison period '{p_raw}'.",
                )
            normalized_periods.append(p_norm)
        if len(normalized_periods) < 2:
            return QueryPlan(
                operation="PERIOD_COMPARISON",
                measure_id=measure_id,
                requires_clarification=True,
                clarification_reason="Please provide at least two months to compare (e.g., September 2026 and October 2026).",
                plan_status="NEEDS_CLARIFICATION",
            )
        return QueryPlan(
            function_name="compare_cpi_periods",
            operation="PERIOD_COMPARISON",
            measure_id=measure_id,
            filters={
                "geography_code": semantic.geography_id,
                "classification_code": semantic.classification_id,
                "sector_code": sector_id,
                "measure_id": measure_id,
                "period_codes": normalized_periods,
            },
            plan_status="READY",
        )

    if requirements.operation == "GEOGRAPHY_COMPARISON":
        geo_codes = requirements.comparison_geographies or ["ALL_INDIA", "TAMIL_NADU"]
        return QueryPlan(
            function_name="get_cpi_by_geography",
            operation="GEOGRAPHY_COMPARISON",
            measure_id=measure_id,
            filters={
                "classification_code": semantic.classification_id,
                "period_code": semantic.period_id,
                "sector_code": sector_id or "COMBINED",
                "measure_id": measure_id,
                "geography_codes": geo_codes,
            },
            plan_status="READY",
        )

    if requirements.operation == "SECTOR_COMPARISON":
        sec_codes = requirements.comparison_sectors or ["COMBINED", "RURAL", "URBAN"]
        return QueryPlan(
            function_name="get_cpi_by_sector",
            operation="SECTOR_COMPARISON",
            measure_id=measure_id,
            filters={
                "geography_code": semantic.geography_id,
                "classification_code": semantic.classification_id,
                "period_code": semantic.period_id,
                "measure_id": measure_id,
                "sector_codes": sec_codes,
            },
            plan_status="READY",
        )

    if requirements.operation == "CATEGORY_COMPARISON":
        return QueryPlan(
            function_name="get_cpi_by_category",
            operation="CATEGORY_COMPARISON",
            measure_id=measure_id,
            filters={
                "geography_code": semantic.geography_id,
                "period_code": semantic.period_id,
                "sector_code": sector_id,
                "measure_id": measure_id,
                "classification_codes": requirements.comparison_categories or [semantic.classification_id],
            },
            plan_status="READY",
        )

    return QueryPlan(
        operation=requirements.operation,
        plan_status="UNSUPPORTED_REQUEST",
        rejection_reason=f"Unsupported operation '{requirements.operation}'.",
    )
