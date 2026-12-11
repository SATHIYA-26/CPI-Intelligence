import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { fetchComparison } from "../services/api";
import type { CompareResponse, MeasureId, MetadataResponse } from "../types/cpi";
import { StatusBadge } from "../components/StatusBadge";

interface ComparePageProps {
  metadata: MetadataResponse | null;
}

export function ComparePage({ metadata }: ComparePageProps) {
  const [compareBy, setCompareBy] = useState<"geography" | "sector" | "period" | "category">("geography");
  const [measureId, setMeasureId] = useState<MeasureId>("INFLATION_RATE");
  const [periodCode, setPeriodCode] = useState("2026-10");
  const [geographyCode, setGeographyCode] = useState("ALL_INDIA");
  const [sectorCode, setSectorCode] = useState("COMBINED");
  const [classificationCode, setClassificationCode] = useState("CPI_GENERAL");
  const [result, setResult] = useState<CompareResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  function defaultTargetsForMode(mode: typeof compareBy): string[] {
    if (mode === "geography") return ["ALL_INDIA", "TAMIL_NADU"];
    if (mode === "sector") return ["COMBINED", "RURAL", "URBAN"];
    if (mode === "period") return ["2026-09", "2026-10"];
    return ["CPI_GENERAL", "01"];
  }

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    fetchComparison({
      compare_by: compareBy,
      targets: defaultTargetsForMode(compareBy),
      geography_code: geographyCode,
      sector_code: sectorCode,
      classification_code: classificationCode,
      period_code: periodCode,
      measure_id: measureId,
    })
      .then((res) => {
        if (active) setResult(res);
      })
      .catch(() => {
        if (active) setError("We're temporarily unable to run this comparison.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [compareBy, measureId, periodCode, geographyCode, sectorCode, classificationCode]);

  const chartData = (result?.records ?? []).map((r) => ({
    label:
      compareBy === "geography"
        ? r.geography
        : compareBy === "sector"
          ? r.sector
          : compareBy === "period"
            ? r.period
            : r.category,
    value: r.value,
  }));

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs space-y-4">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Compare CPI</h1>
          <p className="mt-1 text-sm text-slate-500">
            Compare supported geographies, sectors, months, or categories side by side with unit-safe differences.
          </p>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <select
            aria-label="Compare dimension"
            value={compareBy}
            onChange={(e) => setCompareBy(e.target.value as typeof compareBy)}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
          >
            <option value="geography">All India vs Tamil Nadu</option>
            <option value="sector">Combined vs Rural vs Urban</option>
            <option value="period">September vs October 2026</option>
            <option value="category">CPI General vs Food &amp; Beverages</option>
          </select>

          <select
            aria-label="Compare measure"
            value={measureId}
            onChange={(e) => setMeasureId(e.target.value as MeasureId)}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
          >
            <option value="INFLATION_RATE">Inflation Rate (%)</option>
            <option value="INDEX_VALUE">CPI Index Value (2024=100)</option>
          </select>

          {compareBy !== "geography" && (
            <select
              aria-label="Compare geography filter"
              value={geographyCode}
              onChange={(e) => setGeographyCode(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
            >
              {(metadata?.geographies ?? []).map((g) => (
                <option key={g.geography_code} value={g.geography_code}>
                  {g.official_name}
                </option>
              ))}
            </select>
          )}

          {compareBy !== "sector" && (
            <select
              aria-label="Compare sector filter"
              value={sectorCode}
              onChange={(e) => setSectorCode(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
            >
              {(metadata?.sectors ?? []).map((s) => (
                <option key={s.sector_code} value={s.sector_code}>
                  {s.official_name}
                </option>
              ))}
            </select>
          )}

          {compareBy !== "period" && (
            <select
              aria-label="Compare period filter"
              value={periodCode}
              onChange={(e) => setPeriodCode(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
            >
              {(metadata?.periods ?? []).map((p) => (
                <option key={p.period_code} value={p.period_code}>
                  {p.month_name} {p.year}
                </option>
              ))}
            </select>
          )}

          {compareBy !== "category" && (
            <select
              aria-label="Compare category filter"
              value={classificationCode}
              onChange={(e) => setClassificationCode(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
            >
              <option value="CPI_GENERAL">CPI (General)</option>
              <option value="01">Food and beverages (01)</option>
            </select>
          )}
        </div>
      </section>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800">{error}</div>
      )}

      {result && result.partial_comparison && result.missing_targets.length > 0 && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          Partial comparison: no observations exist in the supplied dataset for{" "}
          <span className="font-semibold">{result.missing_targets.join(", ")}</span> under these filters.
        </div>
      )}

      <section className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
          <h2 className="text-base font-semibold text-slate-900">
            {result ? `${result.measure_label} (${result.unit})` : "Comparison Chart"}
          </h2>
          {loading ? (
            <div className="py-16 text-center text-sm text-slate-500">Loading comparison...</div>
          ) : chartData.length === 0 ? (
            <div className="py-16 text-center text-sm text-slate-500">No observations available for this comparison.</div>
          ) : (
            <div className="mt-4 h-72 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="label" tick={{ fontSize: 12 }} />
                  <YAxis tick={{ fontSize: 12 }} />
                  <Tooltip />
                  <Bar dataKey="value" fill="#3730a3" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs space-y-4">
          <h2 className="text-base font-semibold text-slate-900">Verified Values &amp; Differences</h2>
          {result && result.records.length > 0 ? (
            <>
              <div className="divide-y divide-slate-100">
                {result.records.map((r) => (
                  <div key={r.observation_id} className="flex items-center justify-between py-2.5 text-sm">
                    <div>
                      <div className="font-medium text-slate-900">
                        {r.geography} · {r.sector} · {r.category} ({r.period})
                      </div>
                      <div className="mt-0.5 flex items-center gap-2 text-xs text-slate-500">
                        <span>{r.source_file}</span>
                        <StatusBadge status={r.release_status_display} />
                      </div>
                    </div>
                    <div className="font-semibold tabular-nums">
                      {r.value !== null
                        ? r.measure_id === "INFLATION_RATE"
                          ? `${r.value.toFixed(2)}%`
                          : r.value.toFixed(2)
                        : "Unavailable"}
                    </div>
                  </div>
                ))}
              </div>
              {result.comparisons.length > 0 && (
                <div className="rounded-xl bg-slate-50 p-4 space-y-1.5 text-xs text-slate-700">
                  <div className="font-semibold text-slate-900">Computed Differences</div>
                  {result.comparisons.map((c, idx) => {
                    const unitLbl =
                      c.difference_unit === "percentage_points" ? "percentage points" : "index points";
                    const sign = c.difference > 0 ? "+" : "";
                    return (
                      <div key={idx}>
                        {c.from_label} → {c.to_label}: <span className="font-semibold">{sign}{c.difference.toFixed(2)} {unitLbl}</span>
                        {c.percent_change !== null ? ` (${sign}${c.percent_change.toFixed(2)}%)` : ""}
                      </div>
                    );
                  })}
                </div>
              )}
            </>
          ) : (
            <p className="text-sm text-slate-500">No comparison records to display.</p>
          )}
        </div>
      </section>
    </div>
  );
}
