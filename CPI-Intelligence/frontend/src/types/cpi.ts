export type SystemStatus =
  | "VALID"
  | "NEEDS_CLARIFICATION"
  | "NO_DATA"
  | "INVALID_RESULT"
  | "TOOL_ERROR"
  | "UNSUPPORTED_REQUEST";

export type MeasureId = "INDEX_VALUE" | "INFLATION_RATE";

export interface EvidenceRecord {
  observation_id: string;
  postgres_id: number;
  indicator: string;
  geography: string;
  geography_code: string;
  sector: string;
  sector_code: string;
  category: string;
  classification_code: string;
  hierarchy_level: string;
  period: string;
  month_name: string;
  year: number;
  measure: string;
  measure_id: MeasureId;
  value: number | null;
  unit: string;
  dataset_code: string;
  source_file: string;
  source_record_ref: string;
  source_release_status: string;
  reference_release_status: string;
  release_status_display: string;
  imputation: string | null;
  validation_status: string;
}

export interface ComparisonDelta {
  from_label: string;
  to_label: string;
  from_value: number;
  to_value: number;
  difference: number;
  difference_unit: string;
  percent_change: number | null;
}

export interface QueryResponse {
  request_id: string;
  status: SystemStatus;
  answer: string;
  interpretation: {
    indicator: string;
    geography: string | null;
    sector: string | null;
    category: string | null;
    classification_code: string | null;
    period: string | null;
    measure: string | null;
    unit: string | null;
    operation: string;
  };
  evidence: {
    records: EvidenceRecord[];
    comparisons: ComparisonDelta[];
    missing_targets: string[];
    partial_comparison: boolean;
    warnings: string[];
  };
  source: {
    publisher: string;
    base_year: number;
    source_files: string[];
    release_statuses: string[];
    observation_ids: string[];
  };
  clarification: {
    required: boolean;
    question: string | null;
    options: string[];
    preserved_context: Record<string, string>;
  };
  error: string | null;
}

export interface ObservationListItem {
  observation_id: string;
  geography: string;
  geography_code: string;
  sector: string;
  sector_code: string;
  category: string;
  classification_code: string;
  hierarchy_level: string;
  period: string;
  month_name: string;
  year: number;
  index_value: number | null;
  inflation_rate: number | null;
  release_status: string;
  source_file: string;
}

export interface PaginatedCPIResponse {
  request_id: string;
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  items: ObservationListItem[];
}

export interface TrendPoint {
  period: string;
  month_name: string;
  year: number;
  index_value: number | null;
  inflation_rate: number | null;
  release_status: string;
  source_file: string;
  observation_id: string;
}

export interface TrendsResponse {
  request_id: string;
  geography: string;
  geography_code: string;
  sector: string;
  sector_code: string;
  category: string;
  classification_code: string;
  measure_id: MeasureId | "BOTH";
  unit: string;
  period_range: string[];
  source_files: string[];
  points: TrendPoint[];
}

export interface CompareResponse {
  request_id: string;
  compare_by: "period" | "geography" | "sector" | "category";
  measure_id: MeasureId;
  measure_label: string;
  unit: string;
  records: EvidenceRecord[];
  comparisons: ComparisonDelta[];
  missing_targets: string[];
  partial_comparison: boolean;
  source_files: string[];
}

export interface MetadataResponse {
  request_id: string;
  base_year: number;
  total_observations: number;
  latest_period: string | null;
  period_range: string[];
  geographies: Array<{ geography_code: string; official_name: string; geography_type: string }>;
  sectors: Array<{ sector_code: string; official_name: string }>;
  categories: Array<{
    canonical_code: string;
    official_label: string;
    hierarchy_level: string;
    division: string;
  }>;
  measures: Array<{ measure_id: MeasureId; official_label: string; unit: string }>;
  periods: Array<{ period_code: string; month_name: string; year: number; month_num: number }>;
  datasets: Array<{
    dataset_code: string;
    source_filename: string;
    description: string;
    base_year: number;
    publisher: string;
    row_count: number;
  }>;
}
