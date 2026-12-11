import { ArrowRight, Calendar, Layers, MapPin, ShieldCheck } from "lucide-react";
import type { MetadataResponse, ObservationListItem } from "../types/cpi";
import type { NavPage } from "../components/Navbar";
import { StatusBadge } from "../components/StatusBadge";

interface OverviewPageProps {
  metadata: MetadataResponse | null;
  highlights: ObservationListItem[];
  loading: boolean;
  error: string | null;
  onNavigate: (page: NavPage) => void;
  onAskExample: (question: string) => void;
}

const EXAMPLE_QUESTIONS = [
  "What was India's Combined general CPI inflation rate in October 2026?",
  "Compare All India Combined general CPI inflation between September 2026 and October 2026.",
  "Show the All India Combined Food and beverages CPI inflation trend.",
  "Compare All India and Tamil Nadu general CPI inflation in October 2026.",
  "What was the CPI index value for All India Combined General in October 2026?",
];

export function OverviewPage({
  metadata,
  highlights,
  loading,
  error,
  onNavigate,
  onAskExample,
}: OverviewPageProps) {
  return (
    <div className="space-y-8">
      <section className="rounded-2xl border border-slate-200 bg-white p-6 sm:p-8 shadow-xs">
        <div className="max-w-3xl space-y-4">
          <div className="inline-flex items-center gap-2 rounded-full border border-indigo-200 bg-indigo-50 px-3 py-1 text-xs font-medium text-indigo-800">
            <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
            Official MoSPI eSankhyiki CPI · Base Year 2024 = 100
          </div>
          <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight text-slate-900">
            Explore consumer price trends with clear, evidence-backed answers.
          </h1>
          <p className="text-slate-600 text-sm sm:text-base leading-relaxed">
            Ask natural-language questions about official Indian Consumer Price Index figures, explore detailed food and
            headline categories, inspect monthly trends, and compare regions or sectors with source citations and
            release status preserved on every result.
          </p>
          <div className="flex flex-wrap gap-3 pt-1">
            <button
              type="button"
              onClick={() => onNavigate("ask")}
              className="inline-flex items-center gap-2 rounded-lg bg-indigo-700 px-4 py-2.5 text-sm font-medium text-white hover:bg-indigo-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600"
            >
              Ask a CPI Question
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={() => onNavigate("explore")}
              className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600"
            >
              Explore Dataset
            </button>
          </div>
        </div>
      </section>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800">
          We&apos;re temporarily unable to load summary coverage. Please ensure the API server is running and try again.
        </div>
      )}

      <section aria-label="Coverage summary" className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-slate-500">
            <Calendar className="h-4 w-4 text-indigo-600" aria-hidden="true" />
            Latest Period
          </div>
          <div className="mt-2 text-2xl font-semibold text-slate-900">
            {loading ? "—" : metadata?.latest_period ?? "Unavailable"}
          </div>
          <p className="mt-1 text-xs text-slate-500">
            Coverage: {metadata?.period_range?.length === 2 ? `${metadata.period_range[0]} to ${metadata.period_range[1]}` : "—"}
          </p>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-slate-500">
            <MapPin className="h-4 w-4 text-indigo-600" aria-hidden="true" />
            Geographies
          </div>
          <div className="mt-2 text-2xl font-semibold text-slate-900">
            {loading ? "—" : metadata ? metadata.geographies.length : "—"}
          </div>
          <p className="mt-1 text-xs text-slate-500">
            {metadata ? metadata.geographies.map((g) => g.official_name).join(", ") : "Loading..."}
          </p>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-slate-500">
            <Layers className="h-4 w-4 text-indigo-600" aria-hidden="true" />
            Sectors &amp; Categories
          </div>
          <div className="mt-2 text-2xl font-semibold text-slate-900">
            {loading ? "—" : metadata ? `${metadata.sectors.length} · ${metadata.categories.length}` : "—"}
          </div>
          <p className="mt-1 text-xs text-slate-500">
            {metadata ? metadata.sectors.map((s) => s.official_name).join(", ") : "Loading..."}
          </p>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-slate-500">
            <ShieldCheck className="h-4 w-4 text-indigo-600" aria-hidden="true" />
            Verified Records
          </div>
          <div className="mt-2 text-2xl font-semibold text-slate-900">
            {loading ? "—" : metadata ? metadata.total_observations.toLocaleString() : "—"}
          </div>
          <p className="mt-1 text-xs text-slate-500">
            Across {metadata ? metadata.datasets.length : "—"} official CSV releases
          </p>
        </div>
      </section>

      <section className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-6">
          <h2 className="text-base font-semibold text-slate-900">Try an Example Question</h2>
          <p className="mt-1 text-sm text-slate-500">Select any verified question below to see evidence-backed results.</p>
          <div className="mt-4 space-y-2">
            {EXAMPLE_QUESTIONS.map((q) => (
              <button
                key={q}
                type="button"
                onClick={() => onAskExample(q)}
                className="flex w-full items-center justify-between rounded-lg border border-slate-200 bg-slate-50/70 px-3.5 py-2.5 text-left text-sm text-slate-800 hover:border-indigo-300 hover:bg-indigo-50/50 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600"
              >
                <span>{q}</span>
                <ArrowRight className="h-4 w-4 shrink-0 text-slate-400" aria-hidden="true" />
              </button>
            ))}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-6">
          <h2 className="text-base font-semibold text-slate-900">Latest Verified Headline Snapshots</h2>
          <p className="mt-1 text-sm text-slate-500">Retrieved directly from official CPI records.</p>
          <div className="mt-4 divide-y divide-slate-100">
            {highlights.length === 0 ? (
              <p className="py-6 text-sm text-slate-500">{loading ? "Loading snapshots..." : "No snapshots loaded."}</p>
            ) : (
              highlights.map((item) => (
                <div key={item.observation_id} className="flex items-center justify-between gap-4 py-3">
                  <div>
                    <div className="text-sm font-medium text-slate-900">
                      {item.geography} · {item.sector} · {item.category}
                    </div>
                    <div className="mt-0.5 flex items-center gap-2 text-xs text-slate-500">
                      <span>{item.month_name} {item.year}</span>
                      <StatusBadge status={item.release_status} />
                    </div>
                  </div>
                  <div className="text-right">
                    <div className="text-sm font-semibold text-slate-900">
                      {item.inflation_rate !== null ? `${item.inflation_rate.toFixed(2)}%` : "Unavailable"}
                    </div>
                    <div className="text-xs text-slate-500">
                      Index {item.index_value !== null ? item.index_value.toFixed(2) : "—"}
                    </div>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      </section>
    </div>
  );
}
