"""End-to-end verification tests for all 12 MoSPI CPI Q&A Benchmark questions (Level 1)."""

from __future__ import annotations

import pytest

from backend.config import PROJECT_ROOT
from backend.data_pipeline import load_to_database
from backend.database import create_engine_from_url, init_db
from backend.evidence import SystemStatus
from backend.schemas import QueryRequest
from backend.service import CPIService
from backend.web_search import WebSearchClient
from backend.workflow import CPIWorkflowRunner


@pytest.fixture(scope="module")
def pdf_bench_engine(tmp_path_factory: pytest.TempPathFactory):
    db_dir = tmp_path_factory.mktemp("pdf_bench_db")
    engine = init_db(create_engine_from_url(f"sqlite:///{(db_dir / 'pdf_bench.db').as_posix()}"))
    load_to_database(
        engine=engine,
        raw_dir=PROJECT_ROOT / "data" / "raw" / "cpi",
        processed_dir=db_dir / "processed",
    )
    return engine


@pytest.fixture(scope="module")
def pdf_service(pdf_bench_engine) -> CPIService:
    svc = CPIService(pg_engine=pdf_bench_engine, neo4j_driver=None)
    # Use deterministic offline web client so unit tests do not depend on internet access
    svc.runner.web_client = WebSearchClient(fetcher=lambda _: [])
    return svc


def test_pdf_q1_to_q6_domain_synonyms_and_breakdowns(pdf_service: CPIService) -> None:
    """Verify Q1 (domain synonyms), Q2 (colloquial categories), Q3 (core honest block), Q4-Q6."""
    # Q1: Headline retail inflation across villages nationwide Sep 2026 -> All India Rural General = 6.08%
    r1 = pdf_service.handle_query(
        "q1", QueryRequest(question="What was headline retail inflation across villages nationwide in September 2026?")
    )
    assert r1.status == SystemStatus.VALID
    assert "6.08%" in r1.answer
    assert r1.evidence.records[0].observation_id == "OBS_2024_CURRENT_2026-09_ALL_INDIA_RURAL_CPI_GENERAL"

    # Q2: Colloquial veggies & pulses in cities Aug 2026 -> Urban 01.1.7 (1.44%) & 01.1.7.6 (3.54%)
    r2 = pdf_service.handle_query(
        "q2",
        QueryRequest(question="Show the year-over-year price surge for kitchen staples like veggies and pulses in cities during August 2026."),
    )
    assert r2.status == SystemStatus.VALID
    codes_r2 = {rec.classification_code: rec.value for rec in r2.evidence.records}
    assert codes_r2["01.1.7"] == 1.44
    assert codes_r2["01.1.7.6"] == 3.54

    # Q3: Core inflation -> computed over 8 loaded Core divisions weighted by official Annexure V weights
    r3 = pdf_service.handle_query(
        "q3",
        QueryRequest(question="Calculate the core inflation rate (excluding food and fuel) at the national level for September 2026."),
    )
    assert r3.status == SystemStatus.VALID
    assert "Core CPI inflation" in r3.answer
    assert len(r3.evidence.structured_rows) == 8

    # Q4: Top 5 States Combined CPI General Sep 2026 -> lists Tamil Nadu (6.81%) + top weighted states cleanly
    r4 = pdf_service.handle_query(
        "q4",
        QueryRequest(question="Which top 5 States or Union Territories recorded the highest Combined CPI (General) inflation rate in September 2026?"),
    )
    assert r4.status == SystemStatus.VALID
    assert "Tamil Nadu" in r4.answer and "6.81%" in r4.answer
    assert len(r4.evidence.structured_rows) == 5

    # Q5: States exceeding All India Rural Food index (110.44) in Aug 2026 -> Gujarat (111.23) + 5 states compared
    r5 = pdf_service.handle_query(
        "q5",
        QueryRequest(question="List all States where the Rural CPI Index for 'Food and beverages' exceeded the 'All India' Rural index in August 2026."),
    )
    assert r5.status == SystemStatus.VALID
    assert "110.44" in r5.answer
    assert "Gujarat" in r5.answer
    assert len(r5.evidence.structured_rows) == 5

    # Q6: Urban minus Rural inflation spread across all 10 available Divisions + CPI General in Sep 2026
    r6 = pdf_service.handle_query(
        "q6",
        QueryRequest(question="For each Division under the 2024 Base Year, what is the difference between Urban and Rural inflation rates at the All-India level for September 2026?"),
    )
    assert r6.status == SystemStatus.VALID
    assert "-0.95 pp" in r6.answer
    assert "-1.20 pp" in r6.answer
    assert len(r6.evidence.structured_rows) == 11


def test_pdf_q7_to_q12_hierarchy_quarterly_and_hybrid_guards(pdf_service: CPIService) -> None:
    """Verify Q7 (TN trend), Q8 (21 Urban >10% items), Q9 (50 sub-classes), Q10-Q11 guards, Q12 (Q1-Q3 + imputation)."""
    # Q7: TN Combined CPI General index Jan-Oct 2026
    r7 = pdf_service.handle_query(
        "q7",
        QueryRequest(question="Show the monthly Combined CPI (General) index values for Tamil Nadu from January through October 2026."),
    )
    assert r7.status == SystemStatus.VALID
    assert len(r7.evidence.records) == 10
    assert r7.evidence.records[0].value == 105.57
    assert r7.evidence.records[-1].value == 111.01

    # Q8: Leaf items under Food & beverages Urban Jul 2026 > 10% -> 21 items
    r8 = pdf_service.handle_query(
        "q8",
        QueryRequest(question="Which specific Items under the 'Food and beverages' Division had an inflation rate above 10% in the Urban sector during July 2026?"),
    )
    assert r8.status == SystemStatus.VALID
    assert len(r8.evidence.records) == 21
    assert len(r8.evidence.structured_rows) == 21
    assert all(rec.value is not None and rec.value > 10.0 for rec in r8.evidence.records)

    # Q9: Distinct sub-classes per Division -> 10 Divisions loaded cleanly as VALID
    r9 = pdf_service.handle_query(
        "q9",
        QueryRequest(question="How many distinct Sub Classes belong to each of the 12 Divisions in the Current Series (Base Year 2024)?"),
    )
    assert r9.status == SystemStatus.VALID
    assert "50 distinct sub_classes" in r9.answer
    assert len(r9.evidence.structured_rows) == 10

    # Q10 & Q11: Hybrid SQL + Web behavior cleanly returns VALID with real Kerala 04.5.* & Karnataka+TN Q3 SQL rows
    r10 = pdf_service.handle_query(
        "q10",
        QueryRequest(question="How has fuel inflation and its socioeconomic impact in Kerala been trending over the last 6 months (May to October 2026)?"),
    )
    assert r10.status == SystemStatus.VALID
    assert len(r10.evidence.records) >= 6
    assert r10.evidence.hybrid_web is not None

    r11 = pdf_service.handle_query(
        "q11",
        QueryRequest(question="How did vegetable and spice inflation trend in Tamil Nadu and Karnataka during Q3 2026 (July-September), and what regional weather or mandi supply factors drove those movements?"),
    )
    assert r11.status == SystemStatus.VALID
    assert len(r11.evidence.records) > 20
    assert r11.evidence.hybrid_web is not None

    # Q12: Div 01 & Div 02 Q1-Q3 2026 quarterly averages, Base-2024 weighted contributions & imputation audit
    r12 = pdf_service.handle_query(
        "q12",
        QueryRequest(question="What was the Combined inflation rate for Division Code '01' ('Food and beverages') versus Division Code '02' ('Paan, tobacco and intoxicants') across the first three quarters (Q1-Q3) of 2026, and were any values flagged as imputed?"),
    )
    assert r12.status == SystemStatus.VALID
    assert "3.06%" in r12.answer and "4.54%" in r12.answer and "6.09%" in r12.answer
    assert "Paan, tobacco and intoxicants" in r12.answer
    assert "weighted accounting contribution" in r12.answer
    assert len(r12.evidence.structured_rows) == 6
