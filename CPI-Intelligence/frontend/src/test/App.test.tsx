import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";

const MOCK_METADATA = {
  request_id: "req-1",
  base_year: 2024,
  total_observations: 7042,
  latest_period: "2026-10",
  period_range: ["2026-01", "2026-10"],
  geographies: [
    { geography_code: "ALL_INDIA", official_name: "All India", geography_type: "country" },
    { geography_code: "TAMIL_NADU", official_name: "Tamil Nadu", geography_type: "state" },
  ],
  sectors: [
    { sector_code: "COMBINED", official_name: "Combined" },
    { sector_code: "RURAL", official_name: "Rural" },
    { sector_code: "URBAN", official_name: "Urban" },
  ],
  categories: [
    { canonical_code: "CPI_GENERAL", official_label: "CPI (General)", hierarchy_level: "headline", division: "CPI (General)" },
    { canonical_code: "01", official_label: "Food and beverages", hierarchy_level: "division", division: "Food and beverages" },
  ],
  measures: [
    { measure_id: "INDEX_VALUE", official_label: "CPI Index Value", unit: "index (2024=100)" },
    { measure_id: "INFLATION_RATE", official_label: "CPI Inflation Rate", unit: "percent" },
  ],
  periods: [
    { period_code: "2026-09", month_name: "September", year: 2026, month_num: 9 },
    { period_code: "2026-10", month_name: "October", year: 2026, month_num: 10 },
  ],
  datasets: [
    {
      dataset_code: "MOSPI_1",
      source_filename: "all_india_combined_general_2026_jan_oct.csv",
      description: "All India Combined headline CPI",
      base_year: 2024,
      publisher: "MoSPI eSankhyiki",
      row_count: 10,
    },
  ],
};

const MOCK_HIGHLIGHTS = {
  request_id: "req-2",
  total: 1,
  page: 1,
  page_size: 10,
  total_pages: 1,
  items: [
    {
      observation_id: "OBS_2024_CURRENT_2026-10_ALL_INDIA_COMBINED_CPI_GENERAL",
      geography: "All India",
      geography_code: "ALL_INDIA",
      sector: "Combined",
      sector_code: "COMBINED",
      category: "CPI (General)",
      classification_code: "CPI_GENERAL",
      hierarchy_level: "headline",
      period: "2026-10",
      month_name: "October",
      year: 2026,
      index_value: 110.05,
      inflation_rate: 6.09,
      release_status: "provisional",
      source_file: "all_india_combined_general_2026_jan_oct.csv",
    },
  ],
};

describe("CPI Intelligence Frontend", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/v1/metadata")) {
        return new Response(JSON.stringify(MOCK_METADATA), { status: 200 });
      }
      if (url.includes("/api/v1/cpi?")) {
        return new Response(JSON.stringify(MOCK_HIGHLIGHTS), { status: 200 });
      }
      if (url.includes("/api/v1/query")) {
        const body = JSON.parse(String(init?.body ?? "{}"));
        if (body.question?.includes("influence overall CPI inflation")) {
          return new Response(
            JSON.stringify({
              request_id: "req-analytical",
              status: "VALID",
              answer: "**Question:** Does food inflation influence overall CPI inflation?",
              interpretation: {
                indicator: "Consumer Price Index (CPI)",
                geography: "All India",
                sector: "Combined",
                category: "Food and beverages",
                classification_code: "01",
                period: "2026-01 to 2026-10",
                measure: "CPI Inflation Rate",
                unit: "percent",
                operation: "CAUSAL_ANALYSIS",
                question_intent: "CAUSAL_INFERENCE",
              },
              evidence: { records: [], comparisons: [], missing_targets: [], partial_comparison: false, warnings: [] },
              source: {
                publisher: "MoSPI eSankhyiki",
                base_year: 2024,
                source_files: ["all_india_all_sectors_food_2026_jan_oct.csv", "all_india_combined_general_2026_jan_oct.csv"],
                release_statuses: ["final", "provisional"],
                observation_ids: ["OBS_1", "OBS_2"],
              },
              clarification: { required: false, question: null, options: [], preserved_context: {} },
              analysis: {
                question_intent: "CAUSAL_INFERENCE",
                method_used: "OLS simple linear regression + causal feasibility assessment",
                observations_analyzed: 10,
                period_range: "2026-01 to 2026-10",
                geography: "All India",
                sector: "Combined",
                measure: "CPI Inflation Rate",
                unit: "percent",
                finding: "An association between Food and beverages and CPI (General) can be examined using 10 observations.",
                relationship_summary: "Positive slope = 0.56 (95% CI: [0.50, 0.61]), R-squared = 0.98, Pearson r = 0.99",
                significance_summary: "p < 0.001 (statistically significant at alpha = 0.05)",
                interpretation: "This reflects statistical co-movement rather than isolated causal proof.",
                limitations: [
                  "Food and beverages (01) is a direct weighted component of CPI (General).",
                  "Small observational sample (N=10 months) without exogenous shocks.",
                ],
                required_data: [],
                conclusion: "Association observed, but causation not established.",
                causation_established: false,
                feasibility: {
                  feasible_for_statistics: true,
                  feasible_for_causation: false,
                  observation_count: 10,
                  period_coverage: ["2026-01", "2026-10"],
                  missing_periods: [],
                  missing_value_count: 0,
                  duplicate_count: 0,
                  compatible_measures: true,
                  component_overlap_detected: true,
                  component_overlap_note: "Basket overlap detected.",
                  missing_confounders: [],
                  identification_strategy_available: false,
                  blocking_reasons: [],
                  required_data_notes: [],
                  warnings: [],
                },
              },
              error: null,
            }),
            { status: 200 }
          );
        }
        if (body.question?.includes("December")) {
          return new Response(
            JSON.stringify({
              request_id: "req-nodata",
              status: "NO_DATA",
              answer: "No matching record found.",
              interpretation: {
                indicator: "Consumer Price Index (CPI)",
                geography: "Tamil Nadu",
                sector: "Combined",
                category: "CPI (General)",
                classification_code: "CPI_GENERAL",
                period: "2026-12",
                measure: "CPI Inflation Rate",
                unit: "percent",
                operation: "SINGLE_LOOKUP",
              },
              evidence: { records: [], comparisons: [], missing_targets: [], partial_comparison: false, warnings: [] },
              source: { publisher: "MoSPI eSankhyiki", base_year: 2024, source_files: [], release_statuses: [], observation_ids: [] },
              clarification: { required: false, question: null, options: [], preserved_context: {} },
              error: null,
            }),
            { status: 200 }
          );
        }
        if (body.question?.includes("distinct Sub Classes")) {
          return new Response(
            JSON.stringify({
              request_id: "req-hier",
              status: "VALID",
              answer: "Distinct sub_class counts across 10 COICOP Divisions",
              interpretation: {
                indicator: "Consumer Price Index (CPI)",
                geography: "All India",
                sector: "Combined",
                category: "CPI (General)",
                classification_code: "CPI_GENERAL",
                period: null,
                measure: "CPI Index Value",
                unit: "index (2024=100)",
                operation: "HIERARCHY_COUNT",
              },
              evidence: {
                records: [],
                comparisons: [],
                missing_targets: [],
                partial_comparison: false,
                warnings: [],
                structured_summary_title: "Distinct sub_class counts per Division (Base Year 2024, Current)",
                structured_rows: [
                  { division: "Food and beverages", count_level: "sub_class", distinct_count: 50 },
                  { division: "Transport", count_level: "sub_class", distinct_count: 18 },
                ],
              },
              source: { publisher: "MoSPI eSankhyiki", base_year: 2024, source_files: [], release_statuses: [], observation_ids: [] },
              clarification: { required: false, question: null, options: [], preserved_context: {} },
              error: null,
            }),
            { status: 200 }
          );
        }
        if (body.question?.includes("fuel inflation")) {
          return new Response(
            JSON.stringify({
              request_id: "req-partial",
              status: "PARTIAL_DATA",
              answer: "**Question:** How has fuel inflation in Kerala been trending?\n\n**External Policy & Supply Context (Web Retrieval)**",
              interpretation: {
                indicator: "Consumer Price Index (CPI)",
                geography: "Kerala",
                sector: "Combined",
                category: "Housing, water, electricity, gas and other fuels",
                classification_code: "04",
                period: "2026-05 to 2026-10",
                measure: "CPI Inflation Rate",
                unit: "percent",
                operation: "HYBRID_SQL_WEB",
              },
              evidence: {
                records: [],
                comparisons: [],
                missing_targets: [],
                partial_comparison: true,
                warnings: ["No official CPI observations for 'KERALA' in loaded dataset"],
                hybrid_web: {
                  search_queries: ["Kerala fuel inflation 2026"],
                  web_available: true,
                  web_error: null,
                  validated_sources: [
                    {
                      title: "Kerala power tariff and LPG trends in 2026",
                      url: "https://spb.kerala.gov.in/2026-review",
                      domain: "spb.kerala.gov.in",
                      credibility_tier: "official_government_rbi",
                      trusted: true,
                      extracted_date: "2026-09-18",
                      extracted_period: "2026-09",
                      date_in_scope: true,
                      snippet: "Household electricity charges discussed in state review.",
                    },
                  ],
                  rejected_source_count: 1,
                  sql_coverage_complete: false,
                  missing_sql_notes: ["No official CPI observations for 'KERALA' in loaded dataset"],
                  synthesis_summary: "Partial web context retrieved.",
                  causal_disclaimer:
                    "External policy/weather reports describe contextual factors reported in sources and do not by themselves establish econometric causation from CPI observations alone.",
                },
              },
              source: { publisher: "MoSPI eSankhyiki", base_year: 2024, source_files: [], release_statuses: [], observation_ids: [] },
              clarification: { required: false, question: null, options: [], preserved_context: {} },
              error: null,
            }),
            { status: 200 }
          );
        }
        if (!body.clarification_context && body.question?.includes("India's general")) {
          return new Response(
            JSON.stringify({
              request_id: "req-clar",
              status: "NEEDS_CLARIFICATION",
              answer: "Which sector would you like — Combined, Rural, Urban?",
              interpretation: {
                indicator: "Consumer Price Index (CPI)",
                geography: "All India",
                sector: null,
                category: "CPI (General)",
                classification_code: "CPI_GENERAL",
                period: "2026-10",
                measure: "CPI Inflation Rate",
                unit: "percent",
                operation: "SINGLE_LOOKUP",
              },
              evidence: { records: [], comparisons: [], missing_targets: [], partial_comparison: false, warnings: [] },
              source: { publisher: "MoSPI eSankhyiki", base_year: 2024, source_files: [], release_statuses: [], observation_ids: [] },
              clarification: {
                required: true,
                question: "Which sector would you like — Combined, Rural, Urban?",
                options: ["Combined", "Rural", "Urban"],
                preserved_context: { geography: "All India", category: "CPI_GENERAL", measure: "INFLATION_RATE", period: "2026-10" },
              },
              error: null,
            }),
            { status: 200 }
          );
        }
        return new Response(
          JSON.stringify({
            request_id: "req-valid",
            status: "VALID",
            answer: "For All India (Combined) — CPI (General) in October 2026 (2026-10) [provisional], the CPI Inflation Rate is 6.09%.",
            interpretation: {
              indicator: "Consumer Price Index (CPI)",
              geography: "All India",
              sector: "Combined",
              category: "CPI (General)",
              classification_code: "CPI_GENERAL",
              period: "2026-10",
              measure: "CPI Inflation Rate",
              unit: "percent",
              operation: "SINGLE_LOOKUP",
            },
            evidence: {
              records: [
                {
                  observation_id: "OBS_2024_CURRENT_2026-10_ALL_INDIA_COMBINED_CPI_GENERAL",
                  postgres_id: 1,
                  indicator: "CPI",
                  geography: "All India",
                  geography_code: "ALL_INDIA",
                  sector: "Combined",
                  sector_code: "COMBINED",
                  category: "CPI (General)",
                  classification_code: "CPI_GENERAL",
                  hierarchy_level: "headline",
                  period: "2026-10",
                  month_name: "October",
                  year: 2026,
                  measure: "CPI Inflation Rate",
                  measure_id: "INFLATION_RATE",
                  value: 6.09,
                  unit: "percent",
                  dataset_code: "MOSPI_1",
                  source_file: "all_india_combined_general_2026_jan_oct.csv",
                  source_record_ref: "all_india_combined_general_2026_jan_oct.csv:row=1",
                  source_release_status: "unknown",
                  reference_release_status: "provisional",
                  release_status_display: "provisional",
                  imputation: null,
                  validation_status: "VALID",
                },
              ],
              comparisons: [],
              missing_targets: [],
              partial_comparison: false,
              warnings: [],
            },
            source: {
              publisher: "MoSPI eSankhyiki",
              base_year: 2024,
              source_files: ["all_india_combined_general_2026_jan_oct.csv"],
              release_statuses: ["provisional"],
              observation_ids: ["OBS_2024_CURRENT_2026-10_ALL_INDIA_COMBINED_CPI_GENERAL"],
            },
            clarification: { required: false, question: null, options: [], preserved_context: {} },
            error: null,
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({}), { status: 200 });
    }) as typeof fetch;
  });

  it("renders streamlined Overview without Trends/Compare tabs or internal engineering terms", async () => {
    const { container } = render(<App />);
    await waitFor(() => expect(screen.getByText("7,042")).toBeInTheDocument());
    expect(screen.getByText("2026-10")).toBeInTheDocument();
    expect(screen.queryByText("Try an Example Question")).not.toBeInTheDocument();
    expect(screen.queryByText("Latest Verified Headline Snapshots")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Trends" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Compare" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "About Data" })).not.toBeInTheDocument();

    const text = container.textContent ?? "";
    for (const forbidden of ["LangGraph", "Neo4j", "PostgreSQL", "Cypher", "Pydantic", "Agent 1", "Agent 2", "Ontology"]) {
      expect(text).not.toContain(forbidden);
    }
  });

  it("handles clarification flow and source details in Ask CPI", async () => {
    render(<App />);
    fireEvent.click(screen.getAllByRole("button", { name: "Ask CPI" })[0]);

    const input = screen.getByLabelText("CPI question");
    fireEvent.change(input, { target: { value: "What was India's general CPI inflation in October 2026?" } });
    fireEvent.click(screen.getByRole("button", { name: "Get Answer" }));

    await waitFor(() => expect(screen.getByText("Quick Clarification Needed")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: "Combined" }));

    await waitFor(() => expect(screen.getByText("6.09%")).toBeInTheDocument());
    expect(screen.getByText(/consumer prices for CPI \(General\) in All India/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /View source details/i }));
    expect(screen.getByText(/all_india_combined_general_2026_jan_oct\.csv/)).toBeInTheDocument();
  });

  it("displays user-friendly no-data message in Ask CPI", async () => {
    render(<App />);
    fireEvent.click(screen.getAllByRole("button", { name: "Ask CPI" })[0]);

    const input = screen.getByLabelText("CPI question");
    fireEvent.change(input, { target: { value: "What was Tamil Nadu CPI inflation in December 2026?" } });
    fireEvent.click(screen.getByRole("button", { name: "Get Answer" }));

    await waitFor(() =>
      expect(screen.getByText("I couldn't find a matching observation in the available CPI data.")).toBeInTheDocument()
    );
  });

  it("renders structured analytical card cleanly without overclaiming causation", async () => {
    const { container } = render(<App />);
    fireEvent.click(screen.getAllByRole("button", { name: "Ask CPI" })[0]);

    const input = screen.getByLabelText("CPI question");
    fireEvent.change(input, { target: { value: "Does food inflation influence overall CPI inflation?" } });
    fireEvent.click(screen.getByRole("button", { name: "Get Answer" }));

    await waitFor(() =>
      expect(screen.getByText("Association observed, but causation not established.")).toBeInTheDocument()
    );
    expect(screen.getByText("Causation Not Established")).toBeInTheDocument();
    expect(screen.getByText(/R-squared = 0\.98/)).toBeInTheDocument();
    expect(screen.getByText(/direct weighted component/)).toBeInTheDocument();

    const text = container.textContent ?? "";
    for (const forbidden of ["LangGraph", "Neo4j", "PostgreSQL", "Cypher", "Pydantic"]) {
      expect(text).not.toContain(forbidden);
    }
  });

  it("renders clickable external sources cleanly without partial badges for hybrid queries", async () => {
    render(<App />);
    fireEvent.click(screen.getAllByRole("button", { name: "Ask CPI" })[0]);

    const input = screen.getByLabelText("CPI question");
    fireEvent.change(input, { target: { value: "How has fuel inflation in Kerala been trending?" } });
    fireEvent.click(screen.getByRole("button", { name: "Get Answer" }));

    await waitFor(() =>
      expect(screen.getByRole("link", { name: "Kerala power tariff and LPG trends in 2026" })).toBeInTheDocument()
    );
    expect(screen.queryByText("Partial Data Coverage")).not.toBeInTheDocument();
    const link = screen.getByRole("link", { name: "Kerala power tariff and LPG trends in 2026" });
    expect(link).toHaveAttribute("href", "https://spb.kerala.gov.in/2026-review");
  });

  it("renders Q9 hierarchy counts with human explanation instead of zero observations", async () => {
    render(<App />);
    fireEvent.click(screen.getAllByRole("button", { name: "Ask CPI" })[0]);

    const input = screen.getByLabelText("CPI question");
    fireEvent.change(input, {
      target: { value: "How many distinct Sub Classes belong to each of the 12 Divisions in the Current Series (Base Year 2024)?" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Get Answer" }));

    await waitFor(() => expect(screen.getByText("2 COICOP Divisions (68 distinct sub-classes)")).toBeInTheDocument());
    expect(screen.queryByText(/0 verified observations/i)).not.toBeInTheDocument();
    expect(screen.getByText(/2 COICOP divisions contain 68 distinct sub-classes in total/i)).toBeInTheDocument();
    expect(screen.getByText("Distinct Sub-Classes")).toBeInTheDocument();
  });
});
