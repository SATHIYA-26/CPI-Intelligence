import { useState } from "react";
import {
  AlertCircle,
  BookOpen,
  CalendarDays,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  FileSpreadsheet,
  Percent,
  Scale,
  Tag,
} from "lucide-react";
import type { MetadataResponse } from "../types/cpi";
import { StatusBadge } from "../components/StatusBadge";

interface AboutDataPageProps {
  metadata: MetadataResponse | null;
}

export function AboutDataPage({ metadata }: AboutDataPageProps) {
  const [showFiles, setShowFiles] = useState(false);

  return (
    <div className="space-y-6">
      {/* Friendly Hero Header */}
      <section className="rounded-2xl border border-slate-200 bg-white p-6 sm:p-8 shadow-xs">
        <div className="flex items-start gap-4">
          <div className="hidden sm:flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-indigo-50 text-indigo-700">
            <BookOpen className="h-5 w-5" aria-hidden="true" />
          </div>
          <div className="space-y-2 max-w-3xl">
            <h1 className="text-xl sm:text-2xl font-semibold text-slate-900">Understanding the CPI Data</h1>
            <p className="text-sm sm:text-base text-slate-600 leading-relaxed">
              Every figure shown here comes directly from official Consumer Price Index releases published by
              India&apos;s Ministry of Statistics and Programme Implementation (MoSPI eSankhyiki). Here is a quick,
              plain-language guide to reading the numbers and checking what is covered.
            </p>
          </div>
        </div>
      </section>

      {/* Core Concepts — Easy Visual Cards */}
      <section aria-label="Core CPI concepts" className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs space-y-3">
          <div className="inline-flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-50 text-indigo-700">
            <Scale className="h-4 w-4" aria-hidden="true" />
          </div>
          <h2 className="text-base font-semibold text-slate-900">What is an Index Value?</h2>
          <p className="text-sm text-slate-600 leading-relaxed">
            The CPI index tracks the average price level of everyday goods compared to the{" "}
            <strong>Base Year (2024 = 100)</strong>.
          </p>
          <div className="rounded-xl bg-indigo-50/70 px-3.5 py-2.5 text-xs text-indigo-950">
            <strong>Example:</strong> An index of <strong>110.05</strong> means a basket that cost ₹100 on average in
            2024 costs <strong>₹110.05</strong> in October 2026.
          </div>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs space-y-3">
          <div className="inline-flex h-9 w-9 items-center justify-center rounded-lg bg-emerald-50 text-emerald-700">
            <Percent className="h-4 w-4" aria-hidden="true" />
          </div>
          <h2 className="text-base font-semibold text-slate-900">What is the Inflation Rate?</h2>
          <p className="text-sm text-slate-600 leading-relaxed">
            The inflation rate (<strong>%</strong>) measures how much prices changed compared to the{" "}
            <strong>same month one year earlier</strong>.
          </p>
          <div className="rounded-xl bg-emerald-50/70 px-3.5 py-2.5 text-xs text-emerald-950">
            <strong>Important:</strong> Index values and percentage inflation rates use different units and are never
            mixed together.
          </div>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs space-y-3">
          <div className="inline-flex h-9 w-9 items-center justify-center rounded-lg bg-amber-50 text-amber-700">
            <Tag className="h-4 w-4" aria-hidden="true" />
          </div>
          <h2 className="text-base font-semibold text-slate-900">What Do Release Badges Mean?</h2>
          <p className="text-sm text-slate-600 leading-relaxed">
            Official statistics are often published first as estimates and later confirmed:
          </p>
          <div className="space-y-2 pt-1 text-xs text-slate-700">
            <div className="flex items-center gap-2">
              <StatusBadge status="provisional" />
              <span>Initial release (e.g., October 2026)</span>
            </div>
            <div className="flex items-center gap-2">
              <StatusBadge status="final" />
              <span>Confirmed final figure (e.g., September 2026)</span>
            </div>
            <div className="flex items-center gap-2">
              <StatusBadge status="unknown" />
              <span>Label not specified in supplied file</span>
            </div>
          </div>
        </div>
      </section>

      {/* Coverage vs Limitations — Clear Visual Checklist */}
      <section className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-2xl border border-emerald-200/80 bg-white p-6 shadow-xs space-y-4">
          <div className="flex items-center gap-2.5">
            <CalendarDays className="h-5 w-5 text-emerald-700" aria-hidden="true" />
            <h2 className="text-base font-semibold text-slate-900">What Is Covered in This Dataset</h2>
          </div>
          <ul className="space-y-3 text-sm text-slate-700">
            <li className="flex items-start gap-2.5">
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600 mt-0.5" aria-hidden="true" />
              <span>
                <strong>Time Period:</strong> Monthly data from{" "}
                <strong>January 2026 to October 2026</strong> ({metadata?.periods.length ?? 10} months).
              </span>
            </li>
            <li className="flex items-start gap-2.5">
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600 mt-0.5" aria-hidden="true" />
              <span>
                <strong>All India:</strong> Combined, Rural, and Urban sectors for both{" "}
                <strong>CPI (General)</strong> and <strong>Food &amp; Beverages</strong> (plus detailed subgroups and
                items).
              </span>
            </li>
            <li className="flex items-start gap-2.5">
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600 mt-0.5" aria-hidden="true" />
              <span>
                <strong>Tamil Nadu:</strong> Combined sector for <strong>CPI (General)</strong> (Jan–Oct 2026) and{" "}
                <strong>Food &amp; Beverages</strong> (Sep–Oct 2026).
              </span>
            </li>
          </ul>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs space-y-4">
          <div className="flex items-center gap-2.5">
            <AlertCircle className="h-5 w-5 text-amber-600" aria-hidden="true" />
            <h2 className="text-base font-semibold text-slate-900">Helpful Limitations to Know</h2>
          </div>
          <ul className="space-y-3 text-sm text-slate-600">
            <li className="flex items-start gap-2.5">
              <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-500" aria-hidden="true" />
              <span>
                <strong>State coverage:</strong> Only <strong>All India</strong> and <strong>Tamil Nadu</strong> are
                included; Tamil Nadu data does not have a Rural/Urban split in the supplied files.
              </span>
            </li>
            <li className="flex items-start gap-2.5">
              <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-500" aria-hidden="true" />
              <span>
                <strong>Category scope:</strong> Detailed breakdowns cover <strong>Food &amp; Beverages</strong> and
                overall <strong>CPI (General)</strong>—categories like Fuel, Housing, or Education are not included.
              </span>
            </li>
            <li className="flex items-start gap-2.5">
              <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-500" aria-hidden="true" />
              <span>
                <strong>No guesswork:</strong> If a month, state, or category is missing, the assistant will clearly
                tell you rather than estimating a number.
              </span>
            </li>
          </ul>
        </div>
      </section>

      {/* Collapsible Official Source Files Drawer */}
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <FileSpreadsheet className="h-5 w-5 text-indigo-700" aria-hidden="true" />
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                Official Source Files ({metadata?.datasets.length ?? 10})
              </h2>
              <p className="text-xs text-slate-500">
                Every verified observation traces back to one of these MoSPI CSV releases.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setShowFiles((prev) => !prev)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600"
          >
            {showFiles ? "Hide source files" : "Show source files"}
            {showFiles ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
          </button>
        </div>

        {showFiles && (
          <div className="mt-4 overflow-x-auto rounded-xl border border-slate-200">
            <table className="min-w-full divide-y divide-slate-200 text-sm">
              <thead className="bg-slate-50 text-xs uppercase text-slate-600">
                <tr>
                  <th className="px-4 py-2.5 text-left font-medium">Source File</th>
                  <th className="px-4 py-2.5 text-left font-medium">What It Contains</th>
                  <th className="px-4 py-2.5 text-right font-medium">Records</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {(metadata?.datasets ?? []).map((ds) => (
                  <tr key={ds.dataset_code} className="hover:bg-slate-50/70">
                    <td className="px-4 py-2.5 font-medium text-slate-900 whitespace-nowrap">{ds.source_filename}</td>
                    <td className="px-4 py-2.5 text-slate-600">{ds.description}</td>
                    <td className="px-4 py-2.5 text-right tabular-nums text-slate-700">
                      {ds.row_count.toLocaleString()}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
