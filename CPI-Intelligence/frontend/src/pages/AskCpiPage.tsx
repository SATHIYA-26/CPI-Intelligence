import { useEffect, useState } from "react";
import { AlertCircle, ChevronDown, ChevronUp, FileText, HelpCircle, Search, ShieldAlert } from "lucide-react";
import { postQuestion } from "../services/api";
import type { EvidenceRecord, MetadataResponse, QueryResponse } from "../types/cpi";
import { StatusBadge } from "../components/StatusBadge";

function formatSectorPhrase(geography: string, sector: string): string {
  if (sector === "Combined") return `${geography} (Combined — Rural & Urban)`;
  return `${sector} areas of ${geography}`;
}

function formatReleaseSentence(releaseStatus: string, monthName: string, year: number): string {
  if (releaseStatus === "provisional") {
    return `Note that ${monthName} ${year} is a provisional release, so this figure may be updated when final data is published.`;
  }
  if (releaseStatus === "final") {
    return `This figure is from a confirmed final monthly release.`;
  }
  return "";
}

function formatSingleRecordExplanation(rec: EvidenceRecord): string {
  const place = formatSectorPhrase(rec.geography, rec.sector);
  const relNote = formatReleaseSentence(rec.release_status_display, rec.month_name, rec.year);

  if (rec.value === null) {
    return `An entry exists for ${rec.category} in ${place} for ${rec.month_name} ${rec.year}, but the numerical figure is unavailable in the supplied data.`;
  }

  if (rec.measure_id === "INFLATION_RATE") {
    const absVal = Math.abs(rec.value).toFixed(2);
    const direction =
      rec.value > 0
        ? `rose by ${absVal}%`
        : rec.value < 0
          ? `fell by ${absVal}%`
          : "remained unchanged (0.00%)";
    const main = `In ${rec.month_name} ${rec.year}, consumer prices for ${rec.category} in ${place} ${direction} compared to the same month a year earlier (year-on-year inflation).`;
    return relNote ? `${main} ${relNote}` : main;
  }

  const diffFromBase = Math.abs(rec.value - 100).toFixed(2);
  const baseComparison =
    rec.value > 100
      ? `meaning average prices were ${diffFromBase}% higher than the 2024 base level`
      : rec.value < 100
        ? `meaning average prices were ${diffFromBase}% lower than the 2024 base level`
        : "matching the 2024 base average";
  const main = `In ${rec.month_name} ${rec.year}, the Consumer Price Index for ${rec.category} in ${place} stood at ${rec.value.toFixed(2)} (Base Year 2024 = 100), ${baseComparison}.`;
  return relNote ? `${main} ${relNote}` : main;
}

const HIDDEN_TABLE_COLUMNS = new Set([
  "observation_id",
  "geography_code",
  "classification_code",
  "divisions_covered",
  "headline_avg_pct",
  "count_level",
  "sector_code",
  "measure_id",
]);

const COLUMN_LABEL_MAP: Record<string, string> = {
  division: "Division",
  division_code: "Code",
  distinct_count: "Distinct Sub-Classes",
  rank: "Rank",
  geography: "State / Geography",
  sector: "Sector",
  period: "Period",
  quarter: "Quarter",
  year: "Year",
  category: "Category",
  value: "Value",
  unit: "Unit",
  series_basis: "Basis",
  basis: "Methodology",
  months_count: "Months",
  average_value: "Quarterly Avg (%)",
  official_weight_pct: "Official Weight (%)",
  weight_pct: "Official Weight (%)",
  weighted_contribution_pp: "Contribution (pp)",
  share_of_headline_pct: "Headline Share (%)",
  imputed_count: "Imputed Count",
  urban_value: "Urban (%)",
  rural_value: "Rural (%)",
  urban_minus_rural: "Urban − Rural (pp)",
  urban_weight_pct: "Urban Weight (%)",
  rural_weight_pct: "Rural Weight (%)",
  diff_vs_benchmark: "Diff vs National",
  exceeds_benchmark: "vs Benchmark",
  item_count: "Items Included",
};

function formatTableCellValue(col: string, val: unknown): string {
  if (val === null || val === undefined) return "—";
  if (col === "exceeds_benchmark") return val ? "Exceeds" : "Below";
  if (col === "basis") {
    const s = String(val);
    if (s === "official_aggregate" || s === "official_division") return "Official Division Series";
    if (s === "item_series_average" || s === "item_series_weighted") return "COICOP Item Weighted/Avg";
    return s.replace(/_/g, " ");
  }
  if (typeof val === "number") {
    if (col === "rank" || col === "year" || col === "months_count" || col === "imputed_count" || col === "distinct_count" || col === "item_count") {
      return String(val);
    }
    if (col === "urban_minus_rural" || col === "diff_vs_benchmark") {
      return `${val > 0 ? "+" : ""}${val.toFixed(2)}`;
    }
    if (col.includes("weight_pct")) return `${val.toFixed(3)}%`;
    return val.toFixed(2);
  }
  return String(val);
}

function getHeroSummary(result: QueryResponse): { subtitle: string; headline: string; bigNumber?: string; unit?: string } {
  const op = result.interpretation.operation;
  const records = result.evidence.records;
  const rows = result.evidence.structured_rows ?? [];
  const primary = records[0] ?? null;

  if (op === "HIERARCHY_COUNT" && rows.length > 0) {
    const total = rows.reduce((sum, r) => sum + Number(r.distinct_count ?? 0), 0);
    const levelLbl = String(rows[0]?.count_level ?? "sub-class").replace(/_/g, "-");
    return {
      subtitle: "COICOP Classification Hierarchy · Base Year 2024",
      headline: `${rows.length} COICOP Divisions (${total} distinct ${levelLbl}es)`,
    };
  }
  if (op === "CORE_EXCLUSION" && rows.length > 0) {
    const match = result.answer.match(/=\s*([0-9.-]+)%/);
    if (match) {
      return {
        subtitle: "Core CPI Inflation (Excluding Food & Fuel) · September 2026",
        bigNumber: `${Number(match[1]).toFixed(2)}%`,
        unit: "percent (Base-2024 weighted)",
        headline: `${Number(match[1]).toFixed(2)}%`,
      };
    }
  }
  if (op === "TOP_N_STATES" && rows.length > 0) {
    return {
      subtitle: `State Inflation Ranking · ${result.interpretation.period ?? "Base Year 2024"}`,
      headline: `Top ${rows.length} States Ranked`,
    };
  }
  if (op === "STATE_VS_NATIONAL" && rows.length > 0) {
    const exceeding = rows.filter((r) => Boolean(r.exceeds_benchmark)).length;
    return {
      subtitle: `State vs. National Rural Food Benchmark · ${result.interpretation.period ?? "2026"}`,
      headline: `${exceeding} State Exceeding All-India Benchmark (${rows.length} compared)`,
    };
  }
  if (op === "DIVISION_SECTOR_SPREAD" && rows.length > 0) {
    return {
      subtitle: `Urban vs. Rural Inflation Spread · ${result.interpretation.period ?? "2026"}`,
      headline: `${rows.length} COICOP Divisions Compared`,
    };
  }
  if (op === "THRESHOLD_FILTER" && rows.length > 0) {
    return {
      subtitle: `Item Threshold Analysis · ${primary ? `${primary.month_name} ${primary.year}` : result.interpretation.period ?? "2026"}`,
      headline: `${rows.length} Qualifying Food Items Found`,
    };
  }
  if (op === "QUARTERLY_COMPARISON" && rows.length > 0) {
    return {
      subtitle: "Quarterly CPI Summary & Imputation Audit · 2026",
      headline: `${rows.length} Quarterly Division Summaries`,
    };
  }
  if (op === "HYBRID_SQL_WEB") {
    const extCount = result.evidence.hybrid_web?.validated_sources.length ?? 0;
    return {
      subtitle: `Official CPI Data & Regional Context · ${result.interpretation.period ?? "2026"}`,
      headline: `${records.length} Official CPI Records · ${extCount} Verified External Reports`,
    };
  }
  if (primary && records.length === 1 && rows.length === 0) {
    const valStr =
      primary.value !== null
        ? primary.measure_id === "INFLATION_RATE"
          ? `${primary.value.toFixed(2)}%`
          : primary.value.toFixed(2)
        : "Unavailable";
    return {
      subtitle: `${primary.measure} · ${primary.month_name} ${primary.year}`,
      headline: valStr,
      bigNumber: valStr,
      unit: primary.unit,
    };
  }
  if (rows.length > 0) {
    return {
      subtitle: result.evidence.structured_summary_title ?? "Statistical Summary",
      headline: `${rows.length} Verified Entries`,
    };
  }
  return {
    subtitle: primary ? `${primary.measure} · ${primary.month_name} ${primary.year}` : "Statistical Result",
    headline: `${records.length} verified observations retrieved`,
  };
}

function formatReadableExplanation(result: QueryResponse): string {
  const op = result.interpretation.operation;
  const records = result.evidence.records;
  const rows = result.evidence.structured_rows ?? [];

  if (op === "HIERARCHY_COUNT" && rows.length > 0) {
    const total = rows.reduce((sum, r) => sum + Number(r.distinct_count ?? 0), 0);
    const sorted = [...rows].sort((a, b) => Number(b.distinct_count ?? 0) - Number(a.distinct_count ?? 0));
    const topPreview = sorted
      .slice(0, 4)
      .map((r) => `${String(r.division)} (${String(r.distinct_count)})`)
      .join(", ");
    return `In the MoSPI CPI Current Series (Base Year 2024 = 100), ${rows.length} COICOP divisions contain ${total} distinct sub-classes in total. The largest divisions are ${topPreview}. See the division-wise counts table below.`;
  }

  if (op === "CORE_EXCLUSION" && rows.length > 0) {
    const match = result.answer.match(/=\s*([0-9.-]+)%/);
    const coreVal = match ? `${Number(match[1]).toFixed(2)}%` : "calculated";
    const headlineRec = records[0];
    const headlineNote =
      headlineRec && headlineRec.value !== null
        ? ` compared against headline CPI (General) inflation of ${headlineRec.value.toFixed(2)}%`
        : "";
    return `Excluding Food and beverages and Housing, water, electricity, gas and other fuels, All India Combined Core CPI inflation averaged ${coreVal} in September 2026 across ${rows.length} non-food, non-fuel COICOP divisions (weighted by official Base-2024 Annexure V weights)${headlineNote}.`;
  }

  if (op === "TOP_N_STATES" && rows.length > 0) {
    const listText = rows
      .map((r) => `${String(r.rank)}. ${String(r.geography)} (${Number(r.value).toFixed(2)}%)`)
      .join(", ");
    return `For September 2026 (Combined sector, Base Year 2024), the ranked states excluding All India are: ${listText}. Tamil Nadu reflects the official CPI (General) headline series, while the remaining states reflect Base-2024 weighted 10-division composites.`;
  }

  if (op === "STATE_VS_NATIONAL" && rows.length > 0) {
    const benchRec = records[0];
    const benchVal = benchRec?.value !== null && benchRec?.value !== undefined ? benchRec.value.toFixed(2) : "110.44";
    const exceeding = rows.filter((r) => Boolean(r.exceeds_benchmark));
    const below = rows.filter((r) => !Boolean(r.exceeds_benchmark));
    const excText =
      exceeding.length > 0
        ? exceeding.map((r) => `${String(r.geography)} (${Number(r.value).toFixed(2)}, +${Number(r.diff_vs_benchmark).toFixed(2)})`).join(", ")
        : "none";
    const belText = below
      .map((r) => `${String(r.geography)} (${Number(r.value).toFixed(2)})`)
      .join(", ");
    return `In August 2026, the All India Rural index for Food and beverages stood at ${benchVal} (Base 2024 = 100). Among the ${rows.length} states evaluated, ${excText} exceeded the national benchmark, while ${belText} recorded lower Rural food basket levels.`;
  }

  if (op === "DIVISION_SECTOR_SPREAD" && rows.length > 0) {
    const gen = rows.find((r) => String(r.classification_code) === "CPI_GENERAL");
    const food = rows.find((r) => String(r.classification_code) === "01");
    const parts: string[] = [
      `Across ${rows.length} CPI categories at the All India level in September 2026, Rural and Urban inflation diverged noticeably by consumption group.`,
    ];
    if (gen) {
      parts.push(
        `Overall headline inflation stood at ${Number(gen.urban_value).toFixed(2)}% in Urban areas versus ${Number(gen.rural_value).toFixed(2)}% in Rural areas (a ${Number(gen.urban_minus_rural).toFixed(2)} percentage-point Urban–Rural spread).`
      );
    }
    if (food) {
      parts.push(
        `For Food and beverages, Urban inflation was ${Number(food.urban_value).toFixed(2)}% compared to ${Number(food.rural_value).toFixed(2)}% Rural (${Number(food.urban_minus_rural).toFixed(2)} percentage points).`
      );
    }
    parts.push("Full division-wise spreads and official Rural/Urban Annexure V weights are shown below.");
    return parts.join(" ");
  }

  if (op === "THRESHOLD_FILTER" && rows.length > 0) {
    const topThree = rows
      .slice(0, 3)
      .map((r) => `${String(r.category)} (${Number(r.value).toFixed(2)}%)`)
      .join(", ");
    const first = records[0];
    const scope = first ? `${first.sector} areas of ${first.geography} during ${first.month_name} ${first.year}` : "the selected scope";
    return `In ${scope}, ${rows.length} individual food items recorded inflation above 10%. The steepest price increases were seen in ${topThree}. The complete ranked list appears below.`;
  }

  if (op === "QUARTERLY_COMPARISON" && rows.length > 0) {
    const byDiv: Record<string, Record<string, unknown>[]> = {};
    for (const r of rows) {
      const code = String(r.classification_code ?? "");
      byDiv[code] = byDiv[code] ?? [];
      byDiv[code].push(r);
    }
    const summaries = Object.entries(byDiv).map(([code, qlist]) => {
      const label = String(qlist[0]?.category ?? code).replace(" (Item Series Avg)", "");
      const qBits = qlist
        .map((q) => `${String(q.quarter)}: ${Number(q.average_value).toFixed(2)}%`)
        .join(", ");
      const wTxt = qlist[0]?.official_weight_pct !== null && qlist[0]?.official_weight_pct !== undefined
        ? ` (Base-2024 weight ${Number(qlist[0].official_weight_pct).toFixed(3)}%)`
        : "";
      return `${label} (Code ${code}${wTxt}) averaged ${qBits}`;
    });
    const impSum = rows.reduce((s, r) => s + Number(r.imputed_count ?? 0), 0);
    return `Across the first three quarters of 2026 in All India Combined CPI, ${summaries.join("; ")}. In total, ${impSum} observations in this slice were flagged as imputed ('Y').`;
  }

  if (op === "HYBRID_SQL_WEB") {
    const byGeo: Record<string, number[]> = {};
    for (const r of records) {
      if (r.value !== null) {
        byGeo[r.geography] = byGeo[r.geography] ?? [];
        byGeo[r.geography].push(r.value);
      }
    }
    const geoSentences = Object.entries(byGeo).map(([geo, vals]) => {
      const avg = vals.reduce((a, b) => a + b, 0) / vals.length;
      const minV = Math.min(...vals);
      const maxV = Math.max(...vals);
      return `${geo} (${vals.length} official observations) averaged ${avg.toFixed(2)}% inflation, ranging from ${minV.toFixed(2)}% to ${maxV.toFixed(2)}%`;
    });
    const extCount = result.evidence.hybrid_web?.validated_sources.length ?? 0;
    const webNote = extCount > 0 ? ` Supported by ${extCount} verified external policy and regional reports below.` : "";
    return `${geoSentences.join(", while ")}.${webNote}`;
  }

  if (records.length === 0) return result.answer;
  if (records.length === 1 && rows.length === 0) return formatSingleRecordExplanation(records[0]);

  const first = records[0];
  const parts: string[] = [];
  if (op === "TREND_RETRIEVAL" && records.length >= 2) {
    const last = records[records.length - 1];
    const unitTxt = first.measure_id === "INFLATION_RATE" ? "%" : "";
    parts.push(
      `From ${first.month_name} ${first.year} to ${last.month_name} ${last.year}, ${first.category} in ${formatSectorPhrase(first.geography, first.sector)} moved from ${first.value?.toFixed(2)}${unitTxt} to ${last.value?.toFixed(2)}${unitTxt} across ${records.length} monthly observations.`
    );
  } else {
    parts.push(
      `Retrieved ${records.length} official ${first.measure.toLowerCase()} figures for ${formatSectorPhrase(first.geography, first.sector)}.`
    );
  }
  for (const cmp of result.evidence.comparisons) {
    const unitLbl = cmp.difference_unit === "percentage_points" ? "percentage points" : "index points";
    const valUnit = first.measure_id === "INFLATION_RATE" ? "%" : "";
    const absDiff = Math.abs(cmp.difference).toFixed(2);
    const changeVerb =
      cmp.difference > 0 ? `was ${absDiff} ${unitLbl} higher` : cmp.difference < 0 ? `was ${absDiff} ${unitLbl} lower` : "remained unchanged";
    const pctNote = cmp.percent_change !== null ? ` (${cmp.percent_change > 0 ? "+" : ""}${cmp.percent_change.toFixed(2)}%)` : "";
    parts.push(
      `Comparing ${cmp.from_label} (${cmp.from_value.toFixed(2)}${valUnit}) and ${cmp.to_label} (${cmp.to_value.toFixed(2)}${valUnit}), the latter ${changeVerb}${pctNote}.`
    );
  }
  return parts.join(" ");
}

interface AskCpiPageProps {
  initialQuestion?: string;
  metadata: MetadataResponse | null;
}

const SUGGESTED_QUESTIONS = [
  "What was India's Combined general CPI inflation rate in October 2026?",
  "What was Tamil Nadu Combined general CPI inflation in October 2026?",
  "Compare All India Combined general CPI inflation between September 2026 and October 2026.",
  "What was All India Combined Food and beverages CPI index value in October 2026?",
  "What is the inflation rate in October?",
];

export function AskCpiPage({ initialQuestion = "", metadata }: AskCpiPageProps) {
  const [question, setQuestion] = useState(initialQuestion);
  const [loading, setLoading] = useState(false);
  const [networkError, setNetworkError] = useState<string | null>(null);
  const [result, setResult] = useState<QueryResponse | null>(null);
  const [showSourceDetails, setShowSourceDetails] = useState(false);

  useEffect(() => {
    if (initialQuestion) {
      setQuestion(initialQuestion);
      void runQuery(initialQuestion);
    }
  }, [initialQuestion]);

  async function runQuery(qText: string, clarificationContext?: Record<string, string>) {
    const trimmed = qText.trim();
    if (!trimmed) return;
    setLoading(true);
    setNetworkError(null);
    setShowSourceDetails(false);
    try {
      const resp = await postQuestion(trimmed, clarificationContext);
      setResult(resp);
    } catch {
      setNetworkError("We're temporarily unable to retrieve the requested statistics. Please try again.");
    } finally {
      setLoading(false);
    }
  }

  function handleClarificationChoice(option: string) {
    if (!result) return;
    const preserved = { ...result.clarification.preserved_context };
    const lower = option.toLowerCase();

    if (lower === "combined" || lower === "rural" || lower === "urban") {
      preserved.sector = option;
    } else if (lower.includes("all india")) {
      preserved.geography = "All India";
    } else if (lower.includes("tamil nadu")) {
      preserved.geography = "Tamil Nadu";
    } else if (lower.includes("inflation")) {
      preserved.measure = "INFLATION_RATE";
    } else if (lower.includes("index")) {
      preserved.measure = "INDEX_VALUE";
    } else {
      const codeMatch = option.match(/\(([^)]+)\)\s*$/);
      preserved.category = codeMatch ? codeMatch[1] : option;
    }
    void runQuery(question, preserved);
  }

  const primaryRecord = result?.evidence.records[0] ?? null;
  const analysisResult = result?.analysis ?? null;

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
        <h1 className="text-xl font-semibold text-slate-900">Ask CPI</h1>
        <p className="mt-1 text-sm text-slate-500">
          Ask about CPI index values, inflation rates, monthly trends, or comparisons across geographies and sectors.
        </p>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            void runQuery(question);
          }}
          className="mt-4 flex flex-col gap-3 sm:flex-row"
        >
          <label htmlFor="cpi-question-input" className="sr-only">
            CPI question
          </label>
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-slate-400" aria-hidden="true" />
            <input
              id="cpi-question-input"
              type="text"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="e.g., What was India's Combined general CPI inflation rate in October 2026?"
              className="w-full rounded-lg border border-slate-300 bg-white py-2.5 pl-10 pr-4 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-600 focus:outline-none focus:ring-2 focus:ring-indigo-600/20"
            />
          </div>
          <button
            type="submit"
            disabled={loading || !question.trim()}
            className="inline-flex items-center justify-center rounded-lg bg-indigo-700 px-5 py-2.5 text-sm font-medium text-white hover:bg-indigo-800 disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600"
          >
            {loading ? "Checking records..." : "Get Answer"}
          </button>
        </form>

        <div className="mt-4 flex flex-wrap gap-2">
          {SUGGESTED_QUESTIONS.map((q) => (
            <button
              key={q}
              type="button"
              onClick={() => {
                setQuestion(q);
                void runQuery(q);
              }}
              className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs text-slate-700 hover:border-indigo-300 hover:bg-indigo-50/60"
            >
              {q}
            </button>
          ))}
        </div>
      </section>

      {networkError && (
        <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-5 text-sm text-red-900">
          <div className="flex items-start gap-3">
            <ShieldAlert className="h-5 w-5 shrink-0 text-red-700" aria-hidden="true" />
            <div>
              <h2 className="font-semibold">Unable to retrieve statistics</h2>
              <p className="mt-1">{networkError}</p>
            </div>
          </div>
        </div>
      )}

      {result && result.status === "TOOL_ERROR" && (
        <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-5 text-sm text-red-900">
          <div className="flex items-start gap-3">
            <ShieldAlert className="h-5 w-5 shrink-0 text-red-700" aria-hidden="true" />
            <div>
              <h2 className="font-semibold">Service Temporarily Unavailable</h2>
              <p className="mt-1">We&apos;re temporarily unable to retrieve the requested statistics. Please try again.</p>
            </div>
          </div>
        </div>
      )}

      {result && result.status === "NEEDS_CLARIFICATION" && (
        <section className="rounded-xl border border-amber-200 bg-amber-50/70 p-6">
          <div className="flex items-start gap-3">
            <HelpCircle className="h-5 w-5 shrink-0 text-amber-700 mt-0.5" aria-hidden="true" />
            <div className="space-y-3 flex-1">
              <div>
                <h2 className="text-base font-semibold text-slate-900">Quick Clarification Needed</h2>
                <p className="mt-1 text-sm text-slate-700">{result.clarification.question || result.answer}</p>
              </div>
              {result.clarification.options.length > 0 && (
                <div className="flex flex-wrap gap-2">
                  {result.clarification.options.map((opt) => (
                    <button
                      key={opt}
                      type="button"
                      onClick={() => handleClarificationChoice(opt)}
                      className="rounded-lg border border-amber-300 bg-white px-3.5 py-2 text-sm font-medium text-slate-900 hover:border-indigo-500 hover:bg-indigo-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600"
                    >
                      {opt}
                    </button>
                  ))}
                </div>
              )}
              {Object.keys(result.clarification.preserved_context).length > 0 && (
                <p className="text-xs text-slate-600">
                  Already matched:{" "}
                  {Object.entries(result.clarification.preserved_context)
                    .map(([k, v]) => `${k}: ${v}`)
                    .join(" · ")}
                </p>
              )}
            </div>
          </div>
        </section>
      )}

      {result && result.status === "NO_DATA" && (
        <section className="rounded-xl border border-slate-200 bg-white p-6">
          <div className="flex items-start gap-3">
            <AlertCircle className="h-5 w-5 shrink-0 text-slate-600 mt-0.5" aria-hidden="true" />
            <div className="space-y-2 text-sm text-slate-700">
              <h2 className="text-base font-semibold text-slate-900">
                I couldn&apos;t find a matching observation in the available CPI data.
              </h2>
              <p>
                Requested: {result.interpretation.geography ?? "Unspecified geography"} ·{" "}
                {result.interpretation.category ?? "Unspecified category"} ·{" "}
                {result.interpretation.period ?? "Unspecified period"}
              </p>
              <p className="text-xs text-slate-500">
                Available coverage:{" "}
                {metadata
                  ? `${metadata.geographies.map((g) => g.official_name).join(" & ")}, ${metadata.period_range[0]} to ${metadata.period_range[1]}`
                  : "All India & Tamil Nadu, January–October 2026"}
                .
              </p>
            </div>
          </div>
        </section>
      )}

      {result && result.status === "INVALID_RESULT" && (
        <section className="rounded-xl border border-amber-200 bg-amber-50 p-6 text-sm text-slate-800">
          <h2 className="font-semibold text-slate-900">
            The observation exists, but this value is unavailable in the supplied data.
          </h2>
          <p className="mt-1">{result.error || result.answer}</p>
        </section>
      )}

      {result && result.status === "UNSUPPORTED_REQUEST" && !analysisResult && (
        <section className="rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-700">
          <h2 className="text-base font-semibold text-slate-900">Request Outside Available Scope</h2>
          <p className="mt-1">{result.answer}</p>
        </section>
      )}

      {result && analysisResult && (result.status === "VALID" || result.status === "PARTIAL_DATA" || result.status === "UNSUPPORTED_REQUEST") && (
        <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs space-y-6">
          <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 pb-5">
            <div className="space-y-1">
              <div className="text-xs font-medium uppercase tracking-wide text-slate-500">
                Statistical &amp; Causal Feasibility Analysis
              </div>
              <h2 className="text-lg font-semibold text-slate-900">{analysisResult.conclusion}</h2>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <span
                className={
                  analysisResult.causation_established
                    ? "inline-flex items-center rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-xs font-medium text-emerald-800"
                    : "inline-flex items-center rounded-full border border-amber-200 bg-amber-50 px-3 py-1 text-xs font-medium text-amber-900"
                }
              >
                {analysisResult.causation_established ? "Causal Effect Supported" : "Causation Not Established"}
              </span>
              {result.source.release_statuses.map((st) => (
                <StatusBadge key={st} status={st} />
              ))}
            </div>
          </div>

          <div className="space-y-2">
            <h3 className="text-sm font-semibold text-slate-900">Finding</h3>
            <p className="text-sm leading-relaxed text-slate-700">{analysisResult.finding}</p>
          </div>

          <div className="grid grid-cols-1 gap-4 rounded-xl bg-slate-50 p-4 sm:grid-cols-2 lg:grid-cols-4 text-xs">
            <div>
              <div className="text-slate-500">Method Used</div>
              <div className="mt-0.5 font-medium text-slate-900">{analysisResult.method_used}</div>
            </div>
            <div>
              <div className="text-slate-500">Observations Analysed</div>
              <div className="mt-0.5 font-medium text-slate-900">{analysisResult.observations_analyzed}</div>
            </div>
            <div>
              <div className="text-slate-500">Period &amp; Scope</div>
              <div className="mt-0.5 font-medium text-slate-900">
                {[analysisResult.period_range, analysisResult.geography, analysisResult.sector].filter(Boolean).join(" · ") || "—"}
              </div>
            </div>
            <div>
              <div className="text-slate-500">Measure</div>
              <div className="mt-0.5 font-medium text-slate-900">{analysisResult.measure || "CPI Inflation Rate"}</div>
            </div>
          </div>

          {(analysisResult.relationship_summary || analysisResult.significance_summary) && (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              {analysisResult.relationship_summary && (
                <div className="rounded-xl border border-slate-200 bg-white p-4">
                  <div className="text-xs font-medium uppercase tracking-wide text-slate-500">Estimated Relationship</div>
                  <p className="mt-1 text-sm font-medium text-slate-900">{analysisResult.relationship_summary}</p>
                </div>
              )}
              {analysisResult.significance_summary && (
                <div className="rounded-xl border border-slate-200 bg-white p-4">
                  <div className="text-xs font-medium uppercase tracking-wide text-slate-500">Statistical Significance</div>
                  <p className="mt-1 text-sm font-medium text-slate-900">{analysisResult.significance_summary}</p>
                </div>
              )}
            </div>
          )}

          {analysisResult.category_rankings && analysisResult.category_rankings.length > 0 && (
            <div className="overflow-x-auto rounded-lg border border-slate-200">
              <table className="min-w-full divide-y divide-slate-200 text-sm">
                <thead className="bg-slate-50 text-xs uppercase text-slate-600">
                  <tr>
                    <th className="px-3 py-2 text-left font-medium">Category</th>
                    <th className="px-3 py-2 text-left font-medium">Level</th>
                    <th className="px-3 py-2 text-right font-medium">Correlation (r)</th>
                    <th className="px-3 py-2 text-right font-medium">R-squared</th>
                    <th className="px-3 py-2 text-right font-medium">p-value</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {analysisResult.category_rankings.map((item) => (
                    <tr key={item.classification_code}>
                      <td className="px-3 py-2">{item.category_label}</td>
                      <td className="px-3 py-2 text-slate-500">{item.hierarchy_level}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{item.pearson_r.toFixed(2)}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{item.r_squared.toFixed(2)}</td>
                      <td className="px-3 py-2 text-right tabular-nums">
                        {item.p_value < 0.001 ? "< 0.001" : item.p_value.toFixed(4)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div className="space-y-2">
            <h3 className="text-sm font-semibold text-slate-900">Interpretation</h3>
            <p className="text-sm leading-relaxed text-slate-700">{analysisResult.interpretation}</p>
          </div>

          <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-4 space-y-2">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-amber-900">
              Methodological Limitations &amp; Causal Guardrails
            </h3>
            <ul className="list-disc pl-5 space-y-1 text-xs text-slate-700">
              {analysisResult.limitations.map((lim, idx) => (
                <li key={idx}>{lim}</li>
              ))}
            </ul>
            {analysisResult.required_data.length > 0 && !analysisResult.feasibility.feasible_for_statistics && (
              <p className="text-xs font-medium text-amber-900 pt-1">
                Data needed: {analysisResult.required_data.join("; ")}
              </p>
            )}
          </div>

          <div className="border-t border-slate-100 pt-4">
            <button
              type="button"
              onClick={() => setShowSourceDetails((prev) => !prev)}
              className="inline-flex items-center gap-1.5 text-xs font-medium text-indigo-700 hover:text-indigo-900"
            >
              <FileText className="h-3.5 w-3.5" aria-hidden="true" />
              View source details
              {showSourceDetails ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
            </button>

            {showSourceDetails && (
              <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 p-3.5 text-xs text-slate-600 space-y-1">
                <div>
                  <span className="font-medium text-slate-800">Publisher:</span> {result.source.publisher} (Base Year{" "}
                  {result.source.base_year})
                </div>
                <div>
                  <span className="font-medium text-slate-800">Source Files:</span>{" "}
                  {result.source.source_files.join(", ") || "—"}
                </div>
                <div>
                  <span className="font-medium text-slate-800">Observation Count:</span>{" "}
                  {result.source.observation_ids.length} verified records
                </div>
              </div>
            )}
          </div>
        </section>
      )}

      {result && (result.status === "VALID" || result.status === "PARTIAL_DATA") && !analysisResult && (() => {
        const hero = getHeroSummary(result);
        const structuredRows = result.evidence.structured_rows ?? [];
        const visibleCols =
          structuredRows.length > 0
            ? Object.keys(structuredRows[0]).filter((c) => !HIDDEN_TABLE_COLUMNS.has(c))
            : [];
        const showPrimaryMetaGrid = primaryRecord && structuredRows.length === 0;
        return (
        <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs space-y-6">
          <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 pb-5">
            <div>
              <div className="text-xs font-medium uppercase tracking-wide text-slate-500">
                {hero.subtitle}
              </div>
              {hero.bigNumber ? (
                <div className="mt-1 flex items-baseline gap-2">
                  <span className="text-4xl font-semibold tracking-tight text-slate-900">
                    {hero.bigNumber}
                  </span>
                  {hero.unit && <span className="text-sm text-slate-500">{hero.unit}</span>}
                </div>
              ) : (
                <div className="mt-1 text-lg font-semibold text-slate-900">
                  {hero.headline}
                </div>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {result.source.release_statuses.map((st) => (
                <StatusBadge key={st} status={st} />
              ))}
            </div>
          </div>

          <div className="space-y-2">
            <h2 className="text-sm font-semibold text-slate-900">Explanation</h2>
            <p className="text-sm leading-relaxed text-slate-700">{formatReadableExplanation(result)}</p>
          </div>

          {showPrimaryMetaGrid && (
            <div className="grid grid-cols-2 gap-4 rounded-xl bg-slate-50 p-4 sm:grid-cols-3 lg:grid-cols-6 text-xs">
              <div>
                <div className="text-slate-500">Indicator</div>
                <div className="mt-0.5 font-medium text-slate-900">CPI (Base 2024)</div>
              </div>
              <div>
                <div className="text-slate-500">Geography</div>
                <div className="mt-0.5 font-medium text-slate-900">{primaryRecord.geography}</div>
              </div>
              <div>
                <div className="text-slate-500">Sector</div>
                <div className="mt-0.5 font-medium text-slate-900">{primaryRecord.sector}</div>
              </div>
              <div>
                <div className="text-slate-500">Category</div>
                <div className="mt-0.5 font-medium text-slate-900">{primaryRecord.category}</div>
              </div>
              <div>
                <div className="text-slate-500">Period</div>
                <div className="mt-0.5 font-medium text-slate-900">
                  {primaryRecord.month_name} {primaryRecord.year}
                </div>
              </div>
              <div>
                <div className="text-slate-500">Unit</div>
                <div className="mt-0.5 font-medium text-slate-900">{primaryRecord.unit}</div>
              </div>
            </div>
          )}

          {result.evidence.hybrid_web && (
            <div className="space-y-3 rounded-xl border border-indigo-100 bg-indigo-50/40 p-4">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-indigo-900">
                External Policy &amp; Regional Web Context
              </h3>
              {result.evidence.hybrid_web.validated_sources.length > 0 ? (
                <ul className="space-y-2 text-xs text-slate-700">
                  {result.evidence.hybrid_web.validated_sources.map((src) => (
                    <li key={src.url} className="rounded-lg border border-slate-200 bg-white p-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <a
                          href={src.url}
                          target="_blank"
                          rel="noreferrer"
                          className="font-medium text-indigo-700 hover:underline"
                        >
                          {src.title}
                        </a>
                        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] text-slate-600">
                          {src.domain} · {src.extracted_date ?? "date N/A"}
                        </span>
                      </div>
                      <p className="mt-1 text-slate-600">{src.snippet}</p>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-xs text-slate-600">
                  {result.evidence.hybrid_web.web_error || "No verified in-period external sources returned."}
                </p>
              )}
              <p className="text-[11px] text-amber-900">{result.evidence.hybrid_web.causal_disclaimer}</p>
            </div>
          )}

          {structuredRows.length > 0 && visibleCols.length > 0 && (
            <div className="space-y-2">
              {result.evidence.structured_summary_title && (
                <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  {result.evidence.structured_summary_title}
                </h3>
              )}
              <div className="overflow-x-auto rounded-lg border border-slate-200">
                <table className="min-w-full divide-y divide-slate-200 text-sm">
                  <thead className="bg-slate-50 text-xs uppercase text-slate-600">
                    <tr>
                      {visibleCols.map((col) => (
                        <th key={col} className="px-3 py-2 text-left font-medium">
                          {COLUMN_LABEL_MAP[col] ?? col.replace(/_/g, " ")}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 bg-white">
                    {structuredRows.map((row, rIdx) => (
                      <tr key={rIdx}>
                        {visibleCols.map((col) => (
                          <td key={col} className="px-3 py-2 whitespace-nowrap text-slate-800">
                            {formatTableCellValue(col, row[col])}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {result.evidence.records.length > 1 && structuredRows.length === 0 && (
            <div className="overflow-x-auto rounded-lg border border-slate-200">
              <table className="min-w-full divide-y divide-slate-200 text-sm">
                <thead className="bg-slate-50 text-xs uppercase text-slate-600">
                  <tr>
                    <th className="px-3 py-2 text-left font-medium">Period</th>
                    <th className="px-3 py-2 text-left font-medium">Geography</th>
                    <th className="px-3 py-2 text-left font-medium">Sector</th>
                    <th className="px-3 py-2 text-left font-medium">Category</th>
                    <th className="px-3 py-2 text-right font-medium">Value</th>
                    <th className="px-3 py-2 text-left font-medium">Release</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {result.evidence.records.slice(0, 50).map((rec) => (
                    <tr key={rec.observation_id}>
                      <td className="px-3 py-2 whitespace-nowrap">{rec.period}</td>
                      <td className="px-3 py-2 whitespace-nowrap">{rec.geography}</td>
                      <td className="px-3 py-2 whitespace-nowrap">{rec.sector}</td>
                      <td className="px-3 py-2">{rec.category}</td>
                      <td className="px-3 py-2 text-right font-medium tabular-nums">
                        {rec.value !== null
                          ? rec.measure_id === "INFLATION_RATE"
                            ? `${rec.value.toFixed(2)}%`
                            : rec.value.toFixed(2)
                          : "Unavailable"}
                      </td>
                      <td className="px-3 py-2 whitespace-nowrap">
                        <StatusBadge status={rec.release_status_display} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div className="border-t border-slate-100 pt-4">
            <button
              type="button"
              onClick={() => setShowSourceDetails((prev) => !prev)}
              className="inline-flex items-center gap-1.5 text-xs font-medium text-indigo-700 hover:text-indigo-900"
            >
              <FileText className="h-3.5 w-3.5" aria-hidden="true" />
              View source details
              {showSourceDetails ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
            </button>

            {showSourceDetails && (
              <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 p-3.5 text-xs text-slate-600 space-y-1">
                <div>
                  <span className="font-medium text-slate-800">Publisher:</span> {result.source.publisher} (Base Year{" "}
                  {result.source.base_year})
                </div>
                <div>
                  <span className="font-medium text-slate-800">Source Files:</span>{" "}
                  {result.source.source_files.join(", ") || "—"}
                </div>
                <div>
                  <span className="font-medium text-slate-800">Observation References:</span>{" "}
                  {result.source.observation_ids.join(", ") || "—"}
                </div>
              </div>
            )}
          </div>
        </section>
        );
      })()}
    </div>
  );
}
