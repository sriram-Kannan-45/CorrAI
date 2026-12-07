"""Core Pydantic v2 domain models for CorrelateIQ."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class ReadinessMode(StrEnum):
    """Result of the JTL file readiness check."""

    FULL = "FULL"
    REJECT = "REJECT"


class FileFormat(StrEnum):
    """Detected format of an uploaded JTL file."""

    XML = "xml"
    CSV = "csv"
    UNKNOWN = "unknown"


class ReadinessReport(BaseModel):
    """Validation and readiness metadata for a single JTL file."""

    file_path: str
    mode: ReadinessMode
    detected_format: FileFormat
    file_size_bytes: int = 0
    sample_count: int = 0
    subresult_count: int = 0
    samples_with_response_data: int = 0
    samples_with_request_headers: int = 0
    samples_with_response_headers: int = 0
    has_response_data: bool = False
    has_request_headers: bool = False
    has_response_headers: bool = False
    has_sampler_data: bool = False
    has_url: bool = False
    has_subresults: bool = False
    missing_fields: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    guidance: str = ""
    recommended_properties: str = ""


class Sample(BaseModel):
    """Raw parsed JMeter JTL sample (<httpSample> or <sample>)."""

    index: int
    tag: str = "httpSample"
    ts: int = 0
    t: int = 0
    label: str = ""
    rc: str = ""
    rm: str = ""
    thread_name: str = ""
    success: bool = True
    bytes_received: int = 0
    hostname: str = ""
    url: str = ""
    method: str = ""
    query_string: str = ""
    request_header_raw: str = ""
    response_header_raw: str = ""
    response_data: str = ""
    cookies: str = ""
    sampler_data: str = ""
    subresults: list[Sample] = Field(default_factory=list)


class BodyType(StrEnum):
    """Normalized request body encoding type."""

    NONE = "none"
    FORM_URLENCODED = "form-urlencoded"
    JSON = "json"
    MULTIPART = "multipart"
    XML = "xml"
    RAW = "raw"


class Request(BaseModel):
    """Normalized HTTP request rebuilt from a top-level JTL Sample."""

    index: int
    run_id: int = 1
    label: str = ""
    method: str = "GET"
    protocol: str = "https"
    host: str = ""
    port: int | None = None
    path: str = "/"
    query_params: list[tuple[str, str]] = Field(default_factory=list)
    body: str = ""
    body_type: BodyType = BodyType.NONE
    form_params: list[tuple[str, str]] = Field(default_factory=list)
    cookies_kv: list[tuple[str, str]] = Field(default_factory=list)
    request_headers: dict[str, str] = Field(default_factory=dict)
    response_headers: dict[str, str] = Field(default_factory=dict)
    response_content_type: str = ""
    response_data: str = ""
    status_code: str = ""
    response_message: str = ""
    ts: int = 0
    elapsed_ms: int = 0
    think_time_ms: int = 0
    is_redirect_chain: bool = False
    redirect_count: int = 0
    raw_url: str = ""


class FilteredRequest(BaseModel):
    """Record of a request removed by filtering rules."""

    request: Request
    rule: str
    reason: str


class AlignmentPair(BaseModel):
    """Aligned request pair between Run 1 and Run 2."""

    pair_index: int
    run1_index: int | None = None
    run2_index: int | None = None
    match_type: str = "exact"  # exact | order | fuzzy | unmatched_run1 | unmatched_run2
    confidence: float = 1.0
    run1_request: Request | None = None
    run2_request: Request | None = None


class AlignmentResult(BaseModel):
    """Overall alignment output between Run 1 and Run 2."""

    pairs: list[AlignmentPair] = Field(default_factory=list)
    overall_confidence: float = 0.0
    passed: bool = False
    unmatched_run1: list[int] = Field(default_factory=list)
    unmatched_run2: list[int] = Field(default_factory=list)
    message: str = ""


class DiffClassification(StrEnum):
    """Classification of a differing value between Run 1 and Run 2."""

    USER_INPUT = "USER_INPUT"
    SERVER_GENERATED = "SERVER_GENERATED"
    CLIENT_GENERATED = "CLIENT_GENERATED"
    UNKNOWN = "UNKNOWN"


class ValueLocation(StrEnum):
    """Where a differing value was observed in a request."""

    PATH = "path"
    QUERY = "query"
    BODY_JSON = "body_json"
    BODY_FORM = "body_form"
    BODY_RAW = "body_raw"
    HEADER = "header"


class Diff(BaseModel):
    """Field-level difference observed on an aligned request pair."""

    id: str
    pair_index: int
    run1_request_index: int
    run2_request_index: int
    location: ValueLocation
    field_name: str
    field_path: str
    run1_value: str
    run2_value: str
    classification: DiffClassification = DiffClassification.UNKNOWN
    suggested_function: str | None = None
    reason: str = ""
    ignored: bool = False
    ignore_reason: str = ""


class ExtractorType(StrEnum):
    """JMeter extractor / post-processor type."""

    JSON = "JSONPostProcessor"
    REGEX = "RegexExtractor"
    CSS = "HtmlExtractor"
    BOUNDARY = "BoundaryExtractor"


class CorrelationStatus(StrEnum):
    """Review status of a correlation or review item."""

    APPROVED = "approved"
    NEEDS_REVIEW = "needs_review"
    REJECTED = "rejected"


class Correlation(BaseModel):
    """A dynamic value correlation rule with source, extractor, and usages."""

    id: str
    var_name: str
    correlation_type: str = "correlation"  # correlation | parameter | function
    source_request_index: int | None = None
    source_request_label: str = ""
    extractor_type: ExtractorType | None = None
    expression: str = ""
    css_attribute: str = ""
    left_boundary: str = ""
    right_boundary: str = ""
    scope_all_subsamples: bool = False
    match_number: int = 1
    match_count_run1: int | None = None
    match_count_run2: int | None = None
    default_value: str = ""
    scope_target: str = "body"  # body | headers | url
    encoding: str = "raw"  # raw | url | html | base64
    sample_run1: str = ""
    sample_run2: str = ""
    used_in_requests: list[int] = Field(default_factory=list)
    confidence: float = 0.0
    validated: bool = False
    status: CorrelationStatus = CorrelationStatus.NEEDS_REVIEW
    reason: str = ""
    context_snippet: str = ""
    suggested_function: str | None = None


class UserInputRow(BaseModel):
    """User-supplied input row from CSV or UI table."""

    field: str
    run1_value: str
    run2_value: str
    where_used: str = ""


class Parameter(BaseModel):
    """CSV Data Set parameter generated from user input."""

    id: str
    field: str
    run1_value: str
    run2_value: str
    used_in_requests: list[int] = Field(default_factory=list)
    reason: str = ""


class Transaction(BaseModel):
    """Transaction Controller grouping a sequence of samplers."""

    id: str
    name: str
    request_indices: list[int] = Field(default_factory=list)
    sampler_names: dict[int, str] = Field(default_factory=dict)


class PipelineResult(BaseModel):
    """Complete output from running the CorrelateIQ pipeline."""

    readiness_run1: ReadinessReport
    readiness_run2: ReadinessReport
    run1_requests_total: int = 0
    run2_requests_total: int = 0
    run1_kept: list[Request] = Field(default_factory=list)
    run2_kept: list[Request] = Field(default_factory=list)
    filtered_run1: list[FilteredRequest] = Field(default_factory=list)
    filtered_run2: list[FilteredRequest] = Field(default_factory=list)
    common_headers: dict[str, str] = Field(default_factory=dict)
    default_protocol: str | None = None
    default_host: str | None = None
    default_port: int | None = None
    alignment: AlignmentResult | None = None
    diffs: list[Diff] = Field(default_factory=list)
    correlations: list[Correlation] = Field(default_factory=list)
    parameters: list[Parameter] = Field(default_factory=list)
    transactions: list[Transaction] = Field(default_factory=list)
    jmx_xml: str = ""
    users_csv: str = ""
    report_html: str = ""
    report_csv: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)
