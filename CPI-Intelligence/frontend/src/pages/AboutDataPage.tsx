import type { MetadataResponse } from "../types/cpi";

interface AboutDataPageProps {
  metadata: MetadataResponse | null;
}

export function AboutDataPage({ metadata }: AboutDataPageProps) {
  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-slate-200 bg-white p-6 sm:p-8 shadow-xs space-y-4">
        <h1 className="text-xl font-semibold text-slate-900">About the CPI Data</h1>
        <p className="text-sm text-slate-600 leading-relaxed max-w-3xl">
          This application presents official Consumer Price Index (CPI) statistics published by India&apos;s Ministry of
          Statistics and Programme Implementation (MoSPI eSankhyiki). Every number is retrieved directly from verified
          records with its exact period, sector, source file, and release status.
        </p>

        <div className="grid grid-cols-1 gap-4 pt-2 md:grid-cols-2">
          <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-4">
            <h2 className="text-sm font-semibold text-slate-900">What is an Index Value?</h2>
            <p className="mt-1 text-xs text-slate-600 leading-relaxed">
              The CPI index measures the average price level of a fixed basket of goods and services relative to the{" "}
              <strong>Base Year (2024 = 100)</strong>. An index of 110.05 means prices are 10.05% higher than the 2024
              base average.
            </p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-4">
            <h2 className="text-sm font-semibold text-slate-900">What is the Inflation Rate?</h2>
            <p className="mt-1 text-xs text-slate-600 leading-relaxed">
              The inflation rate (%) represents the year-on-year percentage change in the CPI index compared to the same
              month in the previous year. Index values and inflation rates use different units and are always displayed
              separately.
            </p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-4">
            <h2 className="text-sm font-semibold text-slate-900">What Does Provisional Mean?</h2>
            <p className="mt-1 text-xs text-slate-600 leading-relaxed">
              MoSPI initially releases monthly CPI figures as <strong>provisional</strong> (e.g., October 2026) and
              confirms them as <strong>final</strong> in the following cycle (e.g., September 2026). Earlier months
              without an explicit label in the supplied files are shown honestly as unspecified.
            </p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-4">
            <h2 className="text-sm font-semibold text-slate-900">Coverage &amp; Known Limitations</h2>
            <p className="mt-1 text-xs text-slate-600 leading-relaxed">
              Coverage spans <strong>January–October 2026</strong> for <strong>All India</strong> (Combined, Rural,
              Urban across CPI General and Food &amp; Beverages) and <strong>Tamil Nadu</strong> (Combined sector only:
              CPI General Jan–Oct 2026 and Food &amp; Beverages Sep–Oct 2026). Non-food divisions such as Fuel or Housing
              are not included in the supplied release files.
            </p>
          </div>
        </div>
      </section>

      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs space-y-3">
        <h2 className="text-base font-semibold text-slate-900">Source Datasets Used ({metadata?.datasets.length ?? 10})</h2>
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-sm">
            <thead className="bg-slate-50 text-xs uppercase text-slate-600">
              <tr>
                <th className="px-4 py-2.5 text-left font-medium">Source File</th>
                <th className="px-4 py-2.5 text-left font-medium">Description</th>
                <th className="px-4 py-2.5 text-right font-medium">Rows</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {(metadata?.datasets ?? []).map((ds) => (
                <tr key={ds.dataset_code}>
                  <td className="px-4 py-2.5 font-medium text-slate-900 whitespace-nowrap">{ds.source_filename}</td>
                  <td className="px-4 py-2.5 text-slate-600">{ds.description}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums text-slate-700">{ds.row_count.toLocaleString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
