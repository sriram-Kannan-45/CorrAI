export interface Project {
  id: string;
  name: string;
  created_at: string;
  job_count: number;
}

export interface ReadinessReport {
  file_path: string;
  mode: "FULL" | "REJECT";
  detected_format: "xml" | "csv" | "unknown";
  file_size_bytes: number;
  sample_count: number;
  subresult_count: number;
  samples_with_response_data: number;
  samples_with_request_headers: number;
  samples_with_response_headers: number;
  has_response_data: boolean;
  has_request_headers: boolean;
  has_response_headers: boolean;
  has_sampler_data: boolean;
  has_url: boolean;
  has_subresults: boolean;
  missing_fields: string[];
  reasons: string[];
  guidance: string;
  recommended_properties: string;
}

export interface JobSummary {
  requests_total: number;
  requests_kept: number;
  requests_filtered: number;
  correlations_total: number;
  correlations_approved: number;
  needs_review_count: number;
  parameters_count: number;
  transactions_count: number;
  alignment_confidence: number;
  default_protocol: string | null;
  default_host: string | null;
  default_port: number | null;
}

export interface FilteredItem {
  index: number;
  method: string;
  url: string;
  path: string;
  rule: string;
  reason: string;
  content_type: string;
}

export interface AlignedRequestSummary {
  index: number;
  method: string;
  path: string;
  label: string;
  status_code: string;
}

export interface AlignmentPair {
  pair_index: number;
  run1_index: number | null;
  run2_index: number | null;
  match_type: string;
  confidence: number;
  run1_request: AlignedRequestSummary | null;
  run2_request: AlignedRequestSummary | null;
}

export interface AlignmentResult {
  pairs: AlignmentPair[];
  overall_confidence: number;
  passed: boolean;
  unmatched_run1: number[];
  unmatched_run2: number[];
  message: string;
}

export interface ParameterItem {
  id: string;
  field: string;
  run1_value: string;
  run2_value: string;
  used_in_requests: number[];
  reason: string;
}

export interface TransactionItem {
  id: string;
  name: string;
  request_indices: number[];
  sampler_names: Record<number, string>;
}

export interface UserInputRow {
  field: string;
  run1_value: string;
  run2_value: string;
  where_used: string;
}

export interface Job {
  id: string;
  project_id: string;
  status: "uploaded" | "validated" | "configured" | "running" | "review" | "done" | "failed";
  stage: string;
  mode: "FULL" | "REJECT";
  created_at: string;
  error_message: string;
  readiness_run1: ReadinessReport | null;
  readiness_run2: ReadinessReport | null;
  summary: JobSummary | null;
  config: Record<string, unknown>;
  filtered: FilteredItem[];
  alignment: AlignmentResult | null;
  parameters: ParameterItem[];
  param_mode: "csv" | "udv";
  suggested_inputs: UserInputRow[];
  transactions: TransactionItem[];
  users_csv_preview: string;
  artifacts: string[];
  has_recorded_jmx?: boolean;
  recorded_jmx_matched?: number | null;
  recorded_jmx_samplers_total?: number | null;
}

export interface JobListItem {
  id: string;
  project_id: string;
  project_name: string;
  status: Job["status"];
  stage: string;
  mode: "FULL" | "REJECT";
  created_at: string;
  summary: JobSummary | null;
}

export interface HostFilterSummary {
  host: string;
  protocol: string;
  port: number | null;
  run1_total: number;
  run2_total: number;
  kept_count: number;
  filtered_count: number;
  methods: string[];
  sample_paths: string[];
  status: "kept" | "mixed" | "excluded";
}

export interface KeptPreviewItem {
  index: number;
  method: string;
  host: string;
  port: number | null;
  protocol: string;
  path: string;
  url: string;
  content_type: string;
  status_code: string;
}

export interface FilteredPreviewItem {
  index: number;
  method: string;
  host: string;
  path: string;
  url: string;
  rule: string;
  reason: string;
  content_type: string;
}

export interface FilterPreviewResponse {
  total_run1: number;
  kept_run1: number;
  filtered_run1: number;
  total_run2: number;
  kept_run2: number;
  filtered_run2: number;
  alignment_passed: boolean;
  alignment_confidence: number;
  alignment_message: string;
  hosts: HostFilterSummary[];
  kept_preview: KeptPreviewItem[];
  filtered_preview: FilteredPreviewItem[];
}

export interface CorrelationItem {
  id: string;
  corr_key: string;
  var_name: string;
  correlation_type: string;
  source_request: string;
  source_request_index: number | null;
  expression: string;
  extractor_type: string;
  match_number: number;
  match_count_run1?: number | null;
  match_count_run2?: number | null;
  scope_target: string;
  confidence: number;
  validated: boolean;
  status: "approved" | "needs_review" | "rejected";
  reason: string;
  sample_run1: string;
  sample_run2: string;
  used_in_requests: number[];
  context_snippet: string;
  suggested_function: string;
  is_sensitive: boolean;
}
