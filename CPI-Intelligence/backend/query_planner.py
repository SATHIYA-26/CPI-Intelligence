"""Layer C deterministic query planner: maps SemanticContext + QuestionRequirements to a typed QueryPlan."""

from __future__ import annotations

from typing import Optional

from backend.evidence import QueryPlan, QuestionRequirements
from backend.semantic import SemanticContext, normalize_period_term


def build_query_plan(
    requirements: QuestionRequirements,
    semantic: SemanticContext,
) -> QueryPlan:
    """Construct and validate a deterministic QueryPlan using only approved retrieval functions."""
    # 1. Causal / unsupported / ambiguous semantic states cannot execute uncontrolled queries.
    if requirements.is_causal_question:
        return QueryPlan(
            operation=requirements.operation,
            measure_id=semantic.measure_id,
            plan_status="UNSUPPORTED_REQUEST",
            rejection_reason=(
                "CPI observations alone cannot establish economic causation. "
                "I can show CPI trends or category movements, but not prove causal drivers."
            ),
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

    # 4. Require essential dimensions before executing numerical lookups
    missing_prompts: list[str] = []
    options: list[str] = []

    if not semantic.geography_id and requirements.operation != "GEOGRAPHY_COMPARISON":
        missing_prompts.append("Which geography would you like to check — All India or Tamil Nadu?")
        options = ["All India", "Tamil Nadu"]
    if not semantic.classification_id:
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
