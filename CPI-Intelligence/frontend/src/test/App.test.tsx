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
    fireEvent.click(screen.getByRole("button", { name: /View source details/i }));
    expect(screen.getByText(/all_india_combined_general_2026_jan_oct\.csv/)).toBeInTheDocument();
  });

  it("displays user-friendly no-data message and About Data explanations", async () => {
    render(<App />);
    fireEvent.click(screen.getAllByRole("button", { name: "Ask CPI" })[0]);

    const input = screen.getByLabelText("CPI question");
    fireEvent.change(input, { target: { value: "What was Tamil Nadu CPI inflation in December 2026?" } });
    fireEvent.click(screen.getByRole("button", { name: "Get Answer" }));

    await waitFor(() =>
      expect(screen.getByText("I couldn't find a matching observation in the available CPI data.")).toBeInTheDocument()
    );

    fireEvent.click(screen.getAllByRole("button", { name: "About Data" })[0]);
    expect(screen.getByText("Understanding the CPI Data")).toBeInTheDocument();
    expect(screen.getByText("What is an Index Value?")).toBeInTheDocument();
    expect(screen.getByText("What Do Release Badges Mean?")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Show source files/i }));
    expect(screen.getByText("all_india_combined_general_2026_jan_oct.csv")).toBeInTheDocument();
  });
});
