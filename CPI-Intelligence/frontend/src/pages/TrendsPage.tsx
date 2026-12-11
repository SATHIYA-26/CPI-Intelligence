import { useEffect, useState } from "react";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { fetchTrends } from "../services/api";
import type { MeasureId, MetadataResponse, TrendsResponse } from "../types/cpi";

interface TrendsPageProps {
  metadata: MetadataResponse | null;
}

export function TrendsPage({ metadata }: TrendsPageProps) {
  const [geographyCode, setGeographyCode] = useState("ALL_INDIA");
  const [sectorCode, setSectorCode] = useState("COMBINED");
  const [classificationCode, setClassificationCode] = useState("CPI_GENERAL");
  const [measureId, setMeasureId] = useState<MeasureId | "BOTH">("INFLATION_RATE");
  const [trends, setTrends] = useState<TrendsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const featuredCategories = (metadata?.categories ?? []).filter((c) =>
    ["headline", "division", "group", "class"].includes(c.hierarchy_level)
  );

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    fetchTrends({
      geography_code: geographyCode,
      sector_code: sectorCode,
      classification_code: classificationCode,
      measure_id: measureId,
    })
      .then((res) => {
        if (active) setTrends(res);
      })
      .catch(() => {
        if (active) setError("We're temporarily unable to load trend data.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [geographyCode, sectorCode, classificationCode, measureId]);

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs space-y-4">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">CPI Trends</h1>
          <p className="mt-1 text-sm text-slate-500">
            Track monthly movement with explicit measures and separated units.
          </p>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <select
            aria-label="Trend geography"
            value={geographyCode}
            onChange={(e) => setGeographyCode(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
          >
            {(metadata?.geographies ?? [{ geography_code: "ALL_INDIA", official_name: "All India" }]).map((g) => (
              <option key={g.geography_code} value={g.geography_code}>
                {g.official_name}
              </option>
            ))}
          </select>

          <select
            aria-label="Trend sector"
            value={sectorCode}
            onChange={(e) => setSectorCode(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
          >
            {(metadata?.sectors ?? [{ sector_code: "COMBINED", official_name: "Combined" }]).map((s) => (
              <option key={s.sector_code} value={s.sector_code}>
                {s.official_name}
              </option>
            ))}
          </select>

          <select
            aria-label="Trend category"
            value={classificationCode}
            onChange={(e) => setClassificationCode(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
          >
            {featuredCategories.length > 0 ? (
              featuredCategories.map((c) => (
                <option key={c.canonical_code} value={c.canonical_code}>
                  {c.official_label} ({c.canonical_code})
                </option>
              ))
            ) : (
              <option value="CPI_GENERAL">CPI (General)</option>
            )}
          </select>

          <select
            aria-label="Trend measure"
            value={measureId}
            onChange={(e) => setMeasureId(e.target.value as MeasureId | "BOTH")}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
          >
            <option value="INFLATION_RATE">Inflation Rate (%)</option>
            <option value="INDEX_VALUE">CPI Index Value (2024=100)</option>
            <option value="BOTH">Both (Dual Axes)</option>
          </select>
        </div>
      </section>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800">{error}</div>
      )}

      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold text-slate-900">
              {trends ? `${trends.geography} (${trends.sector}) — ${trends.category}` : "Monthly Trend"}
            </h2>
            <p className="text-xs text-slate-500">
              Unit: {trends?.unit ?? "—"} · Period Range:{" "}
              {trends?.period_range.length === 2 ? `${trends.period_range[0]} to ${trends.period_range[1]}` : "—"}
            </p>
          </div>
          {trends && trends.source_files.length > 0 && (
            <div className="text-xs text-slate-500">Source: {trends.source_files.join(", ")}</div>
          )}
        </div>

        {loading ? (
          <div className="py-16 text-center text-sm text-slate-500">Loading trend chart...</div>
        ) : !trends || trends.points.length === 0 ? (
          <div className="py-16 text-center text-sm text-slate-500">
            No observations are available for this combination in the supplied CPI data.
          </div>
        ) : (
          <div className="h-80 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={trends.points} margin={{ top: 10, right: 20, left: 4, bottom: 8 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="period" tick={{ fontSize: 12 }} />
                {(measureId === "INFLATION_RATE" || measureId === "BOTH") && (
                  <YAxis
                    yAxisId="inflation"
                    orientation="left"
                    tick={{ fontSize: 12 }}
                    label={{ value: "Inflation (%)", angle: -90, position: "insideLeft", fontSize: 12 }}
                  />
                )}
                {(measureId === "INDEX_VALUE" || measureId === "BOTH") && (
                  <YAxis
                    yAxisId="index"
                    orientation={measureId === "BOTH" ? "right" : "left"}
                    domain={["auto", "auto"]}
                    tick={{ fontSize: 12 }}
                    label={{
                      value: "Index (2024=100)",
                      angle: measureId === "BOTH" ? 90 : -90,
                      position: measureId === "BOTH" ? "insideRight" : "insideLeft",
                      fontSize: 12,
                    }}
                  />
                )}
                <Tooltip />
                <Legend />
                {(measureId === "INFLATION_RATE" || measureId === "BOTH") && (
                  <Line
                    yAxisId="inflation"
                    type="monotone"
                    dataKey="inflation_rate"
                    name="Inflation Rate (%)"
                    stroke="#3730a3"
                    strokeWidth={2.5}
                    dot={{ r: 3 }}
                  />
                )}
                {(measureId === "INDEX_VALUE" || measureId === "BOTH") && (
                  <Line
                    yAxisId="index"
                    type="monotone"
                    dataKey="index_value"
                    name="Index Value (2024=100)"
                    stroke="#047857"
                    strokeWidth={2.5}
                    dot={{ r: 3 }}
                  />
                )}
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}
      </section>
    </div>
  );
}
