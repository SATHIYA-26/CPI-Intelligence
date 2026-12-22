export type SystemStatus =
  | "VALID"
  | "PARTIAL_DATA"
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

export interface AnalyticalFeasibility {
  feasible_for_statistics: boolean;
  feasible_for_causation: boolean;
  observation_count: number;
  period_coverage: string[];
  missing_periods: string[];
  missing_value_count: number;
  duplicate_count: number;
  compatible_measures: boolean;
  component_overlap_detected: boolean;
  component_overlap_note: string | null;
  missing_confounders: string[];
  identification_strategy_available: boolean;
  blocking_reasons: string[];
  required_data_notes: string[];
  warnings: string[];
}

export interface AnalyticalRegression {
  dependent_variable: string;
  independent_variables: string[];
  model_type: "simple_linear" | "multiple_linear";
  n_observations: number;
  slope_coefficients: Record<string, number>;
  intercept: number;
  r_squared: number;
  adjusted_r_squared: number | null;
  pearson_r: number | null;
  spearman_rho: number | null;
  p_values: Record<string, number>;
  confidence_intervals_95: Record<string, number[]>;
  residual_std_error: number | null;
  durbin_watson: number | null;
  shapiro_p_value: number | null;
  relationship_direction: "positive" | "negative" | "neutral";
  relationship_strength: "strong" | "moderate" | "weak";
  statistically_significant: boolean;
}

export interface CategoryAssociationItem {
  classification_code: string;
  category_label: string;
  hierarchy_level: string;
  n_observations: number;
  pearson_r: number;
  r_squared: number;
  p_value: number;
  slope: number | null;
}

export interface AnalyticalResult {
  question_intent: string;
  method_used: string;
  observations_analyzed: number;
  period_range: string | null;
  geography: string | null;
  sector: string | null;
  measure: string | null;
  unit: string | null;
  finding: string;
  relationship_summary: string | null;
  significance_summary: string | null;
  interpretation: string;
  limitations: string[];
  required_data: string[];
  conclusion: string;
  causation_established: boolean;
  feasibility: AnalyticalFeasibility;
  regression?: AnalyticalRegression | null;
  category_rankings?: CategoryAssociationItem[];
}

export interface ExternalWebSource {
  title: string;
  url: string;
  domain: string;
  credibility_tier: "official_government_rbi" | "reputed_financial_press" | "unverified";
  trusted: boolean;
  extracted_date: string | null;
  extracted_period: string | null;
  date_in_scope: boolean;
  snippet: string;
  rejection_reason: string | null;
}

export interface HybridWebEvidence {
  search_queries: string[];
  web_available: boolean;
  web_error: string | null;
  validated_sources: ExternalWebSource[];
  rejected_source_count: number;
  sql_coverage_complete: boolean;
  missing_sql_notes: string[];
  synthesis_summary: string;
  causal_disclaimer: string;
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
    question_intent?: string | null;
  };
  evidence: {
    records: EvidenceRecord[];
    comparisons: ComparisonDelta[];
    missing_targets: string[];
    partial_comparison: boolean;
    warnings: string[];
    structured_rows?: Array<Record<string, string | number | null>>;
    structured_summary_title?: string | null;
    external_sources?: ExternalWebSource[];
    hybrid_web?: HybridWebEvidence | null;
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
  analysis?: AnalyticalResult | null;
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
