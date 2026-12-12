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

function formatReadableExplanation(result: QueryResponse): string {
  const records = result.evidence.records;
  if (records.length === 0) return result.answer;
  if (records.length === 1) return formatSingleRecordExplanation(records[0]);

  const first = records[0];
  const parts: string[] = [
    `Retrieved ${records.length} official ${first.measure.toLowerCase()} records for ${first.category} across the selected periods or groups.`,
  ];
  for (const cmp of result.evidence.comparisons) {
    const unitLbl = cmp.difference_unit === "percentage_points" ? "percentage points" : "index points";
    const valUnit = first.measure_id === "INFLATION_RATE" ? "%" : "";
    const absDiff = Math.abs(cmp.difference).toFixed(2);
    const changeVerb =
      cmp.difference > 0 ? `increased by ${absDiff} ${unitLbl}` : cmp.difference < 0 ? `decreased by ${absDiff} ${unitLbl}` : "remained unchanged";
    const pctNote = cmp.percent_change !== null ? ` (${cmp.percent_change > 0 ? "+" : ""}${cmp.percent_change.toFixed(2)}%)` : "";
    parts.push(
      `From ${cmp.from_label} (${cmp.from_value.toFixed(2)}${valUnit}) to ${cmp.to_label} (${cmp.to_value.toFixed(2)}${valUnit}), the figure ${changeVerb}${pctNote}.`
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

      {result && result.status === "UNSUPPORTED_REQUEST" && (
        <section className="rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-700">
          <h2 className="text-base font-semibold text-slate-900">Request Outside Available Scope</h2>
          <p className="mt-1">{result.answer}</p>
        </section>
      )}

      {result && result.status === "VALID" && (
        <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs space-y-6">
          <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 pb-5">
            <div>
              <div className="text-xs font-medium uppercase tracking-wide text-slate-500">
                {primaryRecord ? `${primaryRecord.measure} · ${primaryRecord.month_name} ${primaryRecord.year}` : "Statistical Result"}
              </div>
              {primaryRecord && result.evidence.records.length === 1 ? (
                <div className="mt-1 flex items-baseline gap-2">
                  <span className="text-4xl font-semibold tracking-tight text-slate-900">
                    {primaryRecord.value !== null
                      ? primaryRecord.measure_id === "INFLATION_RATE"
                        ? `${primaryRecord.value.toFixed(2)}%`
                        : primaryRecord.value.toFixed(2)
                      : "Unavailable"}
                  </span>
                  <span className="text-sm text-slate-500">{primaryRecord.unit}</span>
                </div>
              ) : (
                <div className="mt-1 text-lg font-semibold text-slate-900">
                  {result.evidence.records.length} verified observations retrieved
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
            {result.evidence.partial_comparison && result.evidence.missing_targets.length > 0 && (
              <div className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                Unavailable targets in supplied dataset: {result.evidence.missing_targets.join(", ")}
              </div>
            )}
          </div>

          {primaryRecord && (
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

          {result.evidence.records.length > 1 && (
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
                  {result.evidence.records.map((rec) => (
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
      )}
    </div>
  );
}
