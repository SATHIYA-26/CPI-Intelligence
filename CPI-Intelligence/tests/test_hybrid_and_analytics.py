"""Tests for Item 1-5 extensions: dataset audit, external web validation, hybrid SQL+Web, weighted CPI, and causal guardrails."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from backend.causal_analysis import (
    compute_state_comparison_and_trends,
    compute_weighted_cpi_and_contributions,
)
from backend.causal_validation import check_causal_phrasing_safety
from backend.config import PROJECT_ROOT
from backend.data_pipeline import load_to_database
from backend.database import (
    CPIObservation,
    Classification,
    Dataset,
    Geography,
    Sector,
    TimePeriod,
    create_engine_from_url,
    get_session_factory,
    init_db,
)
from backend.evidence import EvidenceRecord, SystemStatus
from backend.schemas import QueryRequest
from backend.service import CPIService
from backend.web_search import (
    WebSearchClient,
    extract_publication_date,
    validate_web_source,
)
from backend.workflow import CPIWorkflowRunner
from scripts.fetch_mospi_cpi import audit_dataset_completeness


def _rec(code: str, label: str, val: float, **overrides: Any) -> EvidenceRecord:
    base = {
        "observation_id": f"OBS_TEST_{code}",
        "postgres_id": 1,
        "geography": "All India",
        "geography_code": "ALL_INDIA",
        "sector": "Combined",
        "sector_code": "COMBINED",
        "category": label,
        "classification_code": code,
        "hierarchy_level": "division",
        "period": "2026-09",
        "month_name": "September",
        "year": 2026,
        "measure": "CPI Inflation Rate",
        "measure_id": "INFLATION_RATE",
        "value": val,
        "unit": "percent",
        "dataset_code": "TEST",
        "source_file": "test.csv",
        "source_record_ref": "test.csv:row=1",
        "source_release_status": "unknown",
        "reference_release_status": "final",
        "release_status_display": "final",
    }
    base.update(overrides)
    return EvidenceRecord(**base)


def test_dataset_completeness_audit() -> None:
    """Verify dataset audit accurately identifies present vs missing MoSPI slices."""
    audit = audit_dataset_completeness()
    assert audit["total_observations"] == 110334
    assert audit["has_all_12_divisions"] is False
    assert audit["has_all_states_and_uts"] is False
    assert audit["missing_benchmark_states"] == []
    assert len(audit["missing_coicop_divisions"]) == 2


def test_web_source_validation_and_date_extraction() -> None:
    """Verify date extraction, domain credibility gating, and out-of-window rejection."""
    assert extract_publication_date("RBI Bulletin", "Tue, 15 Sep 2026 08:30:00 GMT") == ("2026-09-15", "2026-09")
    assert extract_publication_date("KSEB revises tariff on October 12, 2026") == ("2026-10-12", "2026-10")

    trusted_rbi = validate_web_source(
        {
            "title": "RBI Monthly Bulletin September 2026",
            "url": "https://rbi.org.in/scripts/bs_viewcontent.aspx?Id=123",
            "published_at": "Tue, 15 Sep 2026 08:30:00 GMT",
            "snippet": "Household LPG and electricity costs moderated in Kerala.",
        },
        target_start_period="2026-05",
        target_end_period="2026-10",
    )
    assert trusted_rbi.trusted is True
    assert trusted_rbi.credibility_tier == "official_government_rbi"
    assert trusted_rbi.date_in_scope is True

    stale_article = validate_web_source(
        {
            "title": "Old tariff article",
            "url": "https://www.thehindu.com/news/kerala/old-article.ece",
            "published_at": "2024-08-10",
            "snippet": "Old news outside 2026 window.",
        },
        target_start_period="2026-05",
        target_end_period="2026-10",
    )
    assert stale_article.date_in_scope is False
    assert stale_article.trusted is False

    untrusted_blog = validate_web_source(
        {
            "title": "Random blog post",
            "url": "https://random-unverified-blog.example.org/post",
            "published_at": "2026-09-10",
            "snippet": "Unverified claim.",
        },
        target_start_period="2026-05",
        target_end_period="2026-10",
    )
    assert untrusted_blog.credibility_tier == "unverified"
    assert untrusted_blog.trusted is False


def test_hybrid_sql_plus_web_q10_and_q11_with_citations(tmp_path) -> None:
    """Verify Q10 and Q11 combine SQL queries with validated external web citations and offline fallback."""
    engine = init_db(create_engine_from_url(f"sqlite:///{(tmp_path / 'hybrid.db').as_posix()}"))
    load_to_database(engine=engine, raw_dir=PROJECT_ROOT / "data" / "raw" / "cpi", processed_dir=tmp_path / "proc")

    def _mock_fetcher(q: str) -> list[dict[str, Any]]:
        if "kerala" in q.lower():
            return [
                {
                    "title": "Kerala State Planning Board reviews LPG and electricity costs in 2026",
                    "url": "https://spb.kerala.gov.in/reviews/2026-fuel-impact",
                    "published_at": "2026-09-18",
                    "snippet": "State Planning Board noted higher household cooking fuel expenses.",
                },
                {
                    "title": "Spam blog",
                    "url": "https://spam-blog.invalid/article",
                    "published_at": "2026-09-18",
                    "snippet": "Ignored source",
                },
            ]
        if "vegetable" in q.lower() or "mandi" in q.lower() or "tamil nadu" in q.lower():
            return [
                {
                    "title": "Excess September rain hits vegetable arrivals across Tamil Nadu and Karnataka mandis",
                    "url": "https://www.thehindu.com/business/agri-mandi-sep-2026",
                    "published_at": "2026-09-21",
                    "snippet": "APMC market arrivals dropped temporarily following heavy showers.",
                }
            ]
        return []

    runner = CPIWorkflowRunner(pg_engine=engine, neo4j_driver=None, web_client=WebSearchClient(fetcher=_mock_fetcher))

    # Q10: Kerala 04.5.* item-level fuel/electricity SQL + verified web context synthesized with causal disclaimer -> VALID
    r10 = runner.run("How has fuel inflation and its socioeconomic impact in Kerala been trending over the last 6 months (May to October 2026)?")
    assert r10["status"] == SystemStatus.VALID
    assert len(r10["evidence_bundle"].records) >= 6
    hw10 = r10["evidence_bundle"].hybrid_web
    assert hw10 is not None
    assert len(hw10.validated_sources) == 1
    assert hw10.rejected_source_count >= 1
    assert "spb.kerala.gov.in" in r10["final_answer"]
    assert "do not by themselves establish" in r10["final_answer"].lower() or "econometric causation" in r10["final_answer"].lower()

    # Q11: Retrieves Tamil Nadu Sep + Karnataka Q3 vegetables/spices SQL + attaches validated press URL -> VALID
    r11 = runner.run(
        "How did vegetable and spice inflation trend in Tamil Nadu and Karnataka during Q3 2026 (July-September), and what regional weather or mandi supply factors drove those movements?"
    )
    assert r11["status"] == SystemStatus.VALID
    assert len(r11["evidence_bundle"].records) > 20
    assert "thehindu.com" in r11["final_answer"]

    # Offline web search failure still preserves verified SQL items as VALID without fabricating URLs
    def _failing_fetcher(_: str) -> list[dict[str, Any]]:
        raise ConnectionError("Offline")

    offline_runner = CPIWorkflowRunner(pg_engine=engine, neo4j_driver=None, web_client=WebSearchClient(fetcher=_failing_fetcher))
    r10_off = offline_runner.run("How has fuel inflation and its socioeconomic impact in Kerala been trending over the last 6 months (May to October 2026)?")
    assert r10_off["status"] == SystemStatus.VALID
    assert r10_off["evidence_bundle"].hybrid_web.web_available is False
    assert r10_off["evidence_bundle"].hybrid_web.validated_sources == []


def test_weighted_cpi_core_contributions_and_state_trends() -> None:
    """Verify weighted CPI arithmetic, Core exclusion, accounting contributions, and state trend diagnostics."""
    recs = [
        _rec("01", "Food and beverages", 7.36),
        _rec("02", "Pan, tobacco and intoxicants", 4.00),
        _rec("04", "Housing, water, electricity, gas and other fuels", 5.20),
        _rec("03", "Clothing and footwear", 3.50),
    ]
    weights = {"01": 45.86, "02": 2.38, "04": 16.91, "03": 6.53}
    wcpi = compute_weighted_cpi_and_contributions(recs, weights_by_code=weights, exclude_codes=("01", "04"))
    assert wcpi is not None
    assert wcpi.is_accounting_decomposition is True
    assert wcpi.core_excluding_food_fuel is not None
    # Core over (02, 03): (2.38*4.00 + 6.53*3.50) / (2.38 + 6.53) = 32.375 / 8.91 = 3.63
    assert wcpi.core_excluding_food_fuel == 3.63
    assert wcpi.contributions[0].classification_code == "01"

    from backend.retrieval import _load_division_weights_2024

    w_comb = _load_division_weights_2024("COMBINED")
    w_rur = _load_division_weights_2024("RURAL")
    w_urb = _load_division_weights_2024("URBAN")
    assert len(w_comb) == 12
    assert w_comb["01"] == 36.753 and w_rur["01"] == 41.983 and w_urb["01"] == 30.251
    assert w_comb["04"] == 17.665 and w_urb["04"] == 25.0

    # State comparisons and trend slopes
    trend_recs = [
        _rec("CPI_GENERAL", "CPI (General)", 4.0, geography="All India", geography_code="ALL_INDIA", period="2026-01"),
        _rec("CPI_GENERAL", "CPI (General)", 4.5, geography="All India", geography_code="ALL_INDIA", period="2026-02"),
        _rec("CPI_GENERAL", "CPI (General)", 5.0, geography="All India", geography_code="ALL_INDIA", period="2026-03"),
        _rec("CPI_GENERAL", "CPI (General)", 5.0, geography="Tamil Nadu", geography_code="TAMIL_NADU", period="2026-01"),
        _rec("CPI_GENERAL", "CPI (General)", 5.8, geography="Tamil Nadu", geography_code="TAMIL_NADU", period="2026-02"),
        _rec("CPI_GENERAL", "CPI (General)", 6.4, geography="Tamil Nadu", geography_code="TAMIL_NADU", period="2026-03"),
    ]
    comp = compute_state_comparison_and_trends(trend_recs)
    tn_stat = next(g for g in comp["geographies"] if g["geography_code"] == "TAMIL_NADU")
    assert tn_stat["latest_spread_vs_benchmark"] == 1.4
    assert tn_stat["monthly_trend_slope"] == 0.7


def test_causal_phrasing_safety_guardrail() -> None:
    """Verify guardrail rejects disallowed causal overclaims when causation_established=False."""
    ok, _ = check_causal_phrasing_safety("Food inflation is associated with general CPI inflation.", causation_established=False)
    assert ok is True
    ok_bad, msg = check_causal_phrasing_safety("This proves that food inflation drives CPI.", causation_established=False)
    assert ok_bad is False and msg is not None


def test_core_exclusion_works_end_to_end_when_non_food_divisions_exist(tmp_path) -> None:
    """Verify Q3 Core Exclusion executes end-to-end once non-food, non-fuel divisions exist in SQL."""
    engine = init_db(create_engine_from_url(f"sqlite:///{(tmp_path / 'full_div.db').as_posix()}"))
    with get_session_factory(engine)() as session:
        geo = Geography(geography_code="ALL_INDIA", official_name="All India", geography_type="country")
        sec = Sector(sector_code="COMBINED", official_name="Combined")
        per = TimePeriod(period_code="2026-09", year=2026, month_num=9, month_name="September", period_date=date(2026, 9, 1))
        ds = Dataset(
            dataset_code="SIM_FULL",
            dataset_name="Simulated Complete Divisions",
            source_filename="sim_full.csv",
            description="Test full divisions",
            base_year=2024,
            series="Current",
            publisher="MoSPI eSankhyiki",
            row_count=3,
        )
        c1 = Classification(canonical_code="01", official_label="Food and beverages", hierarchy_level="division", division="Food and beverages")
        c2 = Classification(canonical_code="02", official_label="Pan, tobacco and intoxicants", hierarchy_level="division", division="Pan, tobacco and intoxicants")
        c3 = Classification(canonical_code="03", official_label="Clothing and footwear", hierarchy_level="division", division="Clothing and footwear")
        session.add_all([geo, sec, per, ds, c1, c2, c3])
        session.flush()
        for idx, (cls, infl) in enumerate([(c1, 7.36), (c2, 4.10), (c3, 3.50)], start=1):
            session.add(
                CPIObservation(
                    observation_id=f"OBS_SIM_{idx}",
                    base_year=2024,
                    series="Current",
                    geography_id=geo.geography_id,
                    sector_id=sec.sector_id,
                    classification_id=cls.classification_id,
                    period_id=per.period_id,
                    dataset_id=ds.dataset_id,
                    index_value=105.0,
                    inflation_rate=infl,
                    source_release_status="unknown",
                    reference_release_status="final",
                    source_filename="sim_full.csv",
                )
            )
        session.commit()

    svc = CPIService(pg_engine=engine, neo4j_driver=None)
    resp = svc.handle_query(
        "req-core",
        QueryRequest(question="Calculate the core inflation rate (excluding food and fuel) at the national level for September 2026."),
    )
    assert resp.status == SystemStatus.VALID
    assert "3.69%" in resp.answer
    assert "Pan, tobacco and intoxicants" in resp.answer
