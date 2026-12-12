import type {
  MetadataResponse,
  PaginatedCPIResponse,
  QueryResponse,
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
