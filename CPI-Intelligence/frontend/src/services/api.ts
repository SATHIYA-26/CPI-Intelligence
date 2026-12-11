import type {
  CompareResponse,
  MeasureId,
  MetadataResponse,
  PaginatedCPIResponse,
  QueryResponse,
  TrendsResponse,
} from "../types/cpi";

const API_BASE = "/api/v1";

async function requestJson<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!response.ok) {
    throw new Error(`HTTP ${response.status}`);
  }
  return (await response.json()) as T;
}

export function fetchMetadata(): Promise<MetadataResponse> {
  return requestJson<MetadataResponse>(`${API_BASE}/metadata`);
}

export function postQuestion(
  question: string,
  clarificationContext?: Record<string, string>
): Promise<QueryResponse> {
  return requestJson<QueryResponse>(`${API_BASE}/query`, {
    method: "POST",
    body: JSON.stringify({
      question,
      clarification_context: clarificationContext ?? null,
      extraction_mode: "deterministic",
    }),
  });
}

export function fetchObservations(params: Record<string, string | number | undefined>): Promise<PaginatedCPIResponse> {
  const qs = new URLSearchParams();
  for (const [key, val] of Object.entries(params)) {
    if (val !== undefined && val !== "") {
      qs.set(key, String(val));
    }
  }
  return requestJson<PaginatedCPIResponse>(`${API_BASE}/cpi?${qs.toString()}`);
}

export function fetchTrends(params: {
  geography_code: string;
  sector_code: string;
  classification_code: string;
  measure_id: MeasureId | "BOTH";
  start_period?: string;
  end_period?: string;
}): Promise<TrendsResponse> {
  const qs = new URLSearchParams({
    geography_code: params.geography_code,
    sector_code: params.sector_code,
    classification_code: params.classification_code,
    measure_id: params.measure_id,
  });
  if (params.start_period) qs.set("start_period", params.start_period);
  if (params.end_period) qs.set("end_period", params.end_period);
  return requestJson<TrendsResponse>(`${API_BASE}/cpi/trends?${qs.toString()}`);
}

export function fetchComparison(params: {
  compare_by: "period" | "geography" | "sector" | "category";
  targets: string[];
  geography_code: string;
  sector_code: string;
  classification_code: string;
  period_code: string;
  measure_id: MeasureId;
}): Promise<CompareResponse> {
  const qs = new URLSearchParams({
    compare_by: params.compare_by,
    targets: params.targets.join(","),
    geography_code: params.geography_code,
    sector_code: params.sector_code,
    classification_code: params.classification_code,
    period_code: params.period_code,
    measure_id: params.measure_id,
  });
  return requestJson<CompareResponse>(`${API_BASE}/cpi/compare?${qs.toString()}`);
}
