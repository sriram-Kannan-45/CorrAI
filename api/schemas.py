"""Pydantic request and response schemas for the CorrelateIQ FastAPI server."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from correlateiq.model import (
    AlignmentResult,
    ReadinessReport,
    Transaction,
    UserInputRow,
)


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class ProjectUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class ProjectResponse(BaseModel):
    id: str
    name: str
    created_at: datetime
    job_count: int = 0


class JobSummary(BaseModel):
    requests_total: int = 0
    requests_kept: int = 0
    requests_filtered: int = 0
    correlations_total: int = 0
    correlations_approved: int = 0
    needs_review_count: int = 0
    parameters_count: int = 0
    transactions_count: int = 0
    alignment_confidence: float = 0.0
    default_protocol: str | None = None
    default_host: str | None = None
    default_port: int | None = None


class JobConfigPayload(BaseModel):
    app_host: str | None = None
    transaction_names: list[str] = Field(default_factory=list)
    user_inputs: list[UserInputRow] = Field(default_factory=list)
    param_mode: str | None = None  # csv | udv
    include_hosts: list[str] | None = None
    exclude_hosts: list[str] | None = None
    exclude_extensions: list[str] | None = None
    exclude_methods: list[str] | None = None
    exclude_url_regex: list[str] | None = None
    exclude_content_types: list[str] | None = None
    think_time_gap_ms: int | None = None
    min_value_length: int | None = None
    alignment_min_confidence: float | None = None
    mask_sensitive: bool | None = None
    detect_same_value_tokens: bool | None = None
    detect_same_value_dates: bool | None = None
    restored_run1_indices: list[int] = Field(default_factory=list)


class FilterPreviewPayload(BaseModel):
    app_host: str | None = None
    include_hosts: list[str] | None = None
    exclude_hosts: list[str] | None = None
    exclude_extensions: list[str] | None = None
    exclude_methods: list[str] | None = None
    exclude_url_regex: list[str] | None = None
    exclude_content_types: list[str] | None = None
    alignment_min_confidence: float | None = None
    restored_run1_indices: list[int] | None = None


class HostFilterSummaryOut(BaseModel):
    host: str
    protocol: str
    port: int | None = None
    run1_total: int = 0
    run2_total: int = 0
    kept_count: int = 0
    filtered_count: int = 0
    methods: list[str] = Field(default_factory=list)
    sample_paths: list[str] = Field(default_factory=list)
    status: str = "kept"


class KeptPreviewItemOut(BaseModel):
    index: int
    method: str
    host: str
    port: int | None = None
    protocol: str
    path: str
    url: str
    content_type: str = ""
    status_code: str = ""


class FilteredPreviewItemOut(BaseModel):
    index: int
    method: str
    host: str
    path: str
    url: str
    rule: str
    reason: str
    content_type: str = ""


class FilterPreviewResponse(BaseModel):
    total_run1: int = 0
    kept_run1: int = 0
    filtered_run1: int = 0
    total_run2: int = 0
    kept_run2: int = 0
    filtered_run2: int = 0
    alignment_passed: bool = False
    alignment_confidence: float = 0.0
    alignment_message: str = ""
    hosts: list[HostFilterSummaryOut] = Field(default_factory=list)
    kept_preview: list[KeptPreviewItemOut] = Field(default_factory=list)
    filtered_preview: list[FilteredPreviewItemOut] = Field(default_factory=list)


class ParametersUpdatePayload(BaseModel):
    user_inputs: list[UserInputRow] = Field(default_factory=list)
    param_mode: str = "csv"  # csv | udv


class FilteredItemOut(BaseModel):
    index: int
    method: str
    url: str
    path: str
    rule: str
    reason: str
    content_type: str = ""


class ParameterOut(BaseModel):
    id: str
    field: str
    run1_value: str
    run2_value: str
    used_in_requests: list[int]
    reason: str


class CorrelationOut(BaseModel):
    id: str
    corr_key: str
    var_name: str
    correlation_type: str
    source_request: str
    source_request_index: int | None
    expression: str
    extractor_type: str
    match_number: int
    match_count_run1: int | None = None
    match_count_run2: int | None = None
    scope_target: str
    confidence: float
    validated: bool
    status: str
    reason: str
    sample_run1: str
    sample_run2: str
    used_in_requests: list[int]
    context_snippet: str
    suggested_function: str
    is_sensitive: bool = False


class CorrelationPatch(BaseModel):
    status: str | None = None  # approved | rejected | needs_review
    expression: str | None = None
    var_name: str | None = None
    match_number: int | None = None


class CorrelationCreate(BaseModel):
    var_name: str = Field(min_length=1, max_length=120)
    source_request_index: int
    extractor_type: str = "RegexExtractor"  # JSONPostProcessor | RegexExtractor | HtmlExtractor
    expression: str = Field(min_length=1)
    match_number: int = 1
    scope_target: str = "body"  # body | headers
    sample_run1: str = ""
    sample_run2: str = ""
    used_in_requests: list[int] = Field(default_factory=list)


class TransactionMoveRequest(BaseModel):
    request_index: int
    target_tx_id: str


class TransactionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class TransactionRenameRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class RestoreFilteredRequest(BaseModel):
    request_index: int


class JobResponse(BaseModel):
    id: str
    project_id: str
    status: str
    stage: str
    mode: str
    created_at: datetime
    error_message: str = ""
    readiness_run1: ReadinessReport | None = None
    readiness_run2: ReadinessReport | None = None
    summary: JobSummary | None = None
    config: dict[str, Any] = Field(default_factory=dict)
    filtered: list[FilteredItemOut] = Field(default_factory=list)
    alignment: AlignmentResult | None = None
    parameters: list[ParameterOut] = Field(default_factory=list)
    param_mode: str = "csv"
    suggested_inputs: list[UserInputRow] = Field(default_factory=list)
    transactions: list[Transaction] = Field(default_factory=list)
    users_csv_preview: str = ""
    artifacts: list[str] = Field(default_factory=list)
    has_recorded_jmx: bool = False
    recorded_jmx_matched: int | None = None
    recorded_jmx_samplers_total: int | None = None


class JobListItem(BaseModel):
    id: str
    project_id: str
    project_name: str = ""
    status: str
    stage: str
    mode: str
    created_at: datetime
    summary: JobSummary | None = None


class DefaultSettingsPayload(BaseModel):
    yaml_text: str
