import { ArrowRight, Calendar, Layers, MapPin, ShieldCheck } from "lucide-react";
import type { MetadataResponse } from "../types/cpi";
import type { NavPage } from "../components/Navbar";

interface OverviewPageProps {
  metadata: MetadataResponse | null;
  loading: boolean;
  error: string | null;
  onNavigate: (page: NavPage) => void;
}

export function OverviewPage({ metadata, loading, error, onNavigate }: OverviewPageProps) {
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
            Ask natural-language questions about official Indian Consumer Price Index figures and explore detailed food
            and headline categories with source citations and release status preserved on every result.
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
            <button
              type="button"
              onClick={() => onNavigate("about")}
              className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-4 py-2.5 text-sm font-medium text-slate-700 hover:bg-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600"
            >
              About Data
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
    </div>
  );
}
