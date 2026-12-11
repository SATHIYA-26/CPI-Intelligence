import { useEffect, useState } from "react";
import { ArrowUpDown, ChevronLeft, ChevronRight } from "lucide-react";
import { fetchObservations } from "../services/api";
import type { MetadataResponse, PaginatedCPIResponse } from "../types/cpi";
import { StatusBadge } from "../components/StatusBadge";

interface ExploreDataPageProps {
  metadata: MetadataResponse | null;
}

export function ExploreDataPage({ metadata }: ExploreDataPageProps) {
  const [geographyCode, setGeographyCode] = useState("");
  const [sectorCode, setSectorCode] = useState("");
  const [hierarchyLevel, setHierarchyLevel] = useState("");
  const [periodCode, setPeriodCode] = useState("");
  const [search, setSearch] = useState("");
  const [sortBy, setSortBy] = useState<"period" | "geography" | "sector" | "category" | "index_value" | "inflation_rate">("period");
  const [sortOrder, setSortOrder] = useState<"asc" | "desc">("desc");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<PaginatedCPIResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    fetchObservations({
      geography_code: geographyCode || undefined,
      sector_code: sectorCode || undefined,
      hierarchy_level: hierarchyLevel || undefined,
      period_code: periodCode || undefined,
      search: search.trim() || undefined,
      sort_by: sortBy,
      sort_order: sortOrder,
      page,
      page_size: 20,
    })
      .then((res) => {
        if (active) setData(res);
      })
      .catch(() => {
        if (active) setError("We're temporarily unable to load observations. Please try again.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [geographyCode, sectorCode, hierarchyLevel, periodCode, search, sortBy, sortOrder, page]);

  function toggleSort(col: typeof sortBy) {
    setPage(1);
    if (sortBy === col) {
      setSortOrder((prev) => (prev === "asc" ? "desc" : "asc"));
    } else {
      setSortBy(col);
      setSortOrder("desc");
    }
  }

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs space-y-4">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Explore Data</h1>
          <p className="mt-1 text-sm text-slate-500">
            Filter, search, and sort official CPI records across geographies, sectors, levels, and months.
          </p>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <select
            aria-label="Filter by geography"
            value={geographyCode}
            onChange={(e) => {
              setGeographyCode(e.target.value);
              setPage(1);
            }}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900"
          >
            <option value="">All Geographies</option>
            {metadata?.geographies.map((g) => (
              <option key={g.geography_code} value={g.geography_code}>
                {g.official_name}
              </option>
            ))}
          </select>

          <select
            aria-label="Filter by sector"
            value={sectorCode}
            onChange={(e) => {
              setSectorCode(e.target.value);
              setPage(1);
            }}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900"
          >
            <option value="">All Sectors</option>
            {metadata?.sectors.map((s) => (
              <option key={s.sector_code} value={s.sector_code}>
                {s.official_name}
              </option>
            ))}
          </select>

          <select
            aria-label="Filter by level"
            value={hierarchyLevel}
            onChange={(e) => {
              setHierarchyLevel(e.target.value);
              setPage(1);
            }}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900"
          >
            <option value="">All Category Levels</option>
            <option value="headline">Headline (CPI General)</option>
            <option value="division">Division</option>
            <option value="group">Group</option>
            <option value="class">Class</option>
            <option value="sub_class">Sub-class</option>
            <option value="item">Item</option>
          </select>

          <select
            aria-label="Filter by period"
            value={periodCode}
            onChange={(e) => {
              setPeriodCode(e.target.value);
              setPage(1);
            }}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900"
          >
            <option value="">All Months (2026)</option>
            {metadata?.periods.map((p) => (
              <option key={p.period_code} value={p.period_code}>
                {p.month_name} {p.year} ({p.period_code})
              </option>
            ))}
          </select>

          <input
            type="text"
            aria-label="Search category or code"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
            placeholder="Search category (e.g., Pulses)"
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400"
          />
        </div>
      </section>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800">{error}</div>
      )}

      <section className="rounded-2xl border border-slate-200 bg-white shadow-xs overflow-hidden">
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3 text-xs text-slate-600">
          <span>{data ? `${data.total.toLocaleString()} matching records` : "Loading..."}</span>
          <span>Page {data?.page ?? page} of {data?.total_pages ?? 1}</span>
        </div>

        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-sm">
            <thead className="bg-slate-50 text-xs uppercase text-slate-600">
              <tr>
                {(
                  [
                    ["period", "Period"],
                    ["geography", "Geography"],
                    ["sector", "Sector"],
                    ["category", "Category"],
                    ["index_value", "Index (2024=100)"],
                    ["inflation_rate", "Inflation (%)"],
                  ] as const
                ).map(([key, label]) => (
                  <th key={key} className="px-4 py-3 text-left font-medium whitespace-nowrap">
                    <button
                      type="button"
                      onClick={() => toggleSort(key)}
                      className="inline-flex items-center gap-1 hover:text-slate-900"
                    >
                      {label}
                      <ArrowUpDown className="h-3 w-3" aria-hidden="true" />
                    </button>
                  </th>
                ))}
                <th className="px-4 py-3 text-left font-medium whitespace-nowrap">Release</th>
                <th className="px-4 py-3 text-left font-medium whitespace-nowrap">Source File</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {loading ? (
                <tr>
                  <td colSpan={8} className="px-4 py-8 text-center text-sm text-slate-500">
                    Loading CPI observations...
                  </td>
                </tr>
              ) : !data || data.items.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-4 py-8 text-center text-sm text-slate-500">
                    No observations match the selected filters.
                  </td>
                </tr>
              ) : (
                data.items.map((row) => (
                  <tr key={row.observation_id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-2.5 whitespace-nowrap font-medium text-slate-900">{row.period}</td>
                    <td className="px-4 py-2.5 whitespace-nowrap">{row.geography}</td>
                    <td className="px-4 py-2.5 whitespace-nowrap">{row.sector}</td>
                    <td className="px-4 py-2.5">
                      <div className="font-medium text-slate-900">{row.category}</div>
                      <div className="text-xs text-slate-500">
                        {row.classification_code} · {row.hierarchy_level}
                      </div>
                    </td>
                    <td className="px-4 py-2.5 whitespace-nowrap tabular-nums">
                      {row.index_value !== null ? row.index_value.toFixed(2) : "Unavailable"}
                    </td>
                    <td className="px-4 py-2.5 whitespace-nowrap font-medium tabular-nums">
                      {row.inflation_rate !== null ? `${row.inflation_rate.toFixed(2)}%` : "Unavailable"}
                    </td>
                    <td className="px-4 py-2.5 whitespace-nowrap">
                      <StatusBadge status={row.release_status} />
                    </td>
                    <td className="px-4 py-2.5 whitespace-nowrap text-xs text-slate-500">{row.source_file}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {data && data.total_pages > 1 && (
          <div className="flex items-center justify-between border-t border-slate-200 px-5 py-3">
            <button
              type="button"
              disabled={page <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 disabled:opacity-40"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
              Previous
            </button>
            <button
              type="button"
              disabled={page >= data.total_pages}
              onClick={() => setPage((p) => Math.min(data.total_pages, p + 1))}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 disabled:opacity-40"
            >
              Next
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </div>
        )}
      </section>
    </div>
  );
}
