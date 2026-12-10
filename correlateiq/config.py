"""Configuration schema and YAML loader for CorrelateIQ."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field


class IngestionConfig(BaseModel):
    """Settings governing JTL file ingestion limits."""

    max_file_size_mb: int = Field(default=500, ge=1)


class StorageConfig(BaseModel):
    """Settings for local workspace and upload storage."""

    max_upload_mb: int = Field(default=500, ge=1)
    data_dir: str = "./data"


class FilterConfig(BaseModel):
    """Rules for filtering static resources and third-party traffic."""

    include_hosts: list[str] = Field(default_factory=list)
    exclude_hosts: list[str] = Field(
        default_factory=lambda: [
            "*google-analytics.com",
            "*googletagmanager.com",
            "*doubleclick.net",
            "*googlesyndication.com",
            "*googleadservices.com",
            "*adservice.google.com",
            "*accounts.google.com",
            "*clients*.google.com",
            "*safebrowsing.googleapis.com",
            "*update.googleapis.com",
            "*gvt1.com",
            "*gvt2.com",
            "*facebook.net",
            "*connect.facebook.net",
            "*hotjar.com",
            "*segment.io",
            "*segment.com",
            "*mixpanel.com",
            "*amplitude.com",
            "*newrelic.com",
            "*nr-data.net",
            "*sentry.io",
            "*clarity.ms",
            "*bat.bing.com",
            "*prod.do.dsp.mp.microsoft.com",
            "*events.data.microsoft.com",
            "*edge.microsoft.com",
            "*smartscreen.microsoft.com",
            "*telemetry.mozilla.org",
            "*detectportal.firefox.com",
            "*push.services.mozilla.com",
            "*fonts.googleapis.com",
            "*fonts.gstatic.com",
            "*datadoghq.com",
            "*cloudflareinsights.com",
            "*fullstory.com",
            "*heapanalytics.com",
            "*pendo.io",
            "*intercom.io",
            "*launchdarkly.com",
            "*cookielaw.org",
            "*onetrust.com",
            "*dynatrace.com",
            "*eum-appdynamics.com",
            "*bugsnag.com",
            "*rollbar.com",
            "*omtrdc.net",
            "*demdex.net",
            "*2o7.net",
            "*digicert.com",
            "*letsencrypt.org",
            "ocsp.*",
            "crl.*",
            "*ads.linkedin.com",
            "snap.licdn.com",
            "*doubleverify.com",
            "*criteo.com",
            "*taboola.com",
            "*outbrain.com",
            "*adsrvr.org",
            "*appsflyer.com",
            "*clevertap.com",
            "*webengage.com",
            "*moengage.com",
            "*useinsider.com",
            "*quantummetric.com",
            "*go-mpulse.net",
            "*akstat.io",
            "*analytics.tiktok.com",
        ]
    )
    exclude_extensions: list[str] = Field(
        default_factory=lambda: [
            "css",
            "js",
            "mjs",
            "png",
            "jpg",
            "jpeg",
            "gif",
            "svg",
            "ico",
            "cur",
            "bmp",
            "tif",
            "tiff",
            "woff",
            "woff2",
            "ttf",
            "eot",
            "otf",
            "map",
            "webp",
            "avif",
            "mp4",
            "webm",
            "mp3",
            "wav",
            "ogg",
            "flv",
            "swf",
            "wasm",
            "webmanifest",
            "gz",
            "br",
        ]
    )
    exclude_methods: list[str] = Field(default_factory=lambda: ["OPTIONS"])
    exclude_url_regex: list[str] = Field(
        default_factory=lambda: [
            "gs_ri=chrome-ext-ansg",
            r"/favicon\.ico(?:$|\?)",
            r"\.map(?:$|\?)",
            r"facebook\.com/(?:tr|plugins/)(?:$|\?|/)",
            r"t\.co/i/adsct",
        ]
    )
    exclude_content_types: list[str] = Field(
        default_factory=lambda: [
            "image/*",
            "font/*",
            "video/*",
            "audio/*",
            "application/font-*",
            "application/x-font-*",
            "application/wasm",
            "application/manifest+json",
            "application/ocsp-response",
            "text/cache-manifest",
            "text/css",
            "application/javascript",
            "text/javascript",
            "application/x-javascript",
        ]
    )


class AlignmentConfig(BaseModel):
    """Thresholds for aligning Run 1 and Run 2 requests."""

    min_confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    fuzzy_threshold: float = Field(default=0.6, ge=0.0, le=1.0)


class DiffConfig(BaseModel):
    """Settings for diffing and classifying dynamic values."""

    min_value_length: int = Field(default=6, ge=1)
    ignore_values: list[str] = Field(
        default_factory=lambda: ["true", "false", "null", "0", "1"]
    )
    sensitive_field_patterns: list[str] = Field(
        default_factory=lambda: [
            "password",
            "passwd",
            "pwd",
            "secret",
            "token",
            "authorization",
            "cookie",
            "set-cookie",
            "api_key",
            "apikey",
            "auth",
            "session",
        ]
    )


class CorrelationSettings(BaseModel):
    """Correlation and masking preferences."""

    mask_sensitive: bool = True
    mask_prefix_chars: int = Field(default=3, ge=0)
    check_encodings: list[str] = Field(default_factory=lambda: ["raw", "url", "html"])
    detect_same_value_tokens: bool = True
    detect_same_value_dates: bool = True
    dynamic_field_patterns: list[str] = Field(
        default_factory=lambda: [
            "token",
            "csrf",
            "xsrf",
            "nonce",
            "session",
            "sess",
            "auth",
            "jwt",
            "bearer",
            "secret",
            "sig",
            "signature",
            "hash",
            "salt",
            "ticket",
            "viewstate",
            "requestverificationtoken",
            "antiforgery",
            "apikey",
            "api_key",
            "otp",
            "challenge",
            "verifier",
            "correlation",
            "trace",
            "txn",
            "transaction",
            "booking",
            "reservation",
            "pnr",
            "order",
            "invoice",
            "payment",
            "reference",
            "confirmation",
            "build",
            "etag",
            "tenant",
            "guid",
            "uuid",
            "timestamp",
            "date",
            "userid",
            "user_id",
            "account",
            "customer",
            "cust",
            "client",
            "cart",
            "quote",
            "lead",
            "deal",
            "case",
            "claim",
            "policy",
            "contract",
            "batch",
            "job",
            "task",
            "run",
            "workflow",
            "flow",
            "req",
            "request",
            "state",
            "ref",
            "num",
            "number",
            "uid",
            "sid",
            "cid",
            "oid",
            "pid",
            "tid",
            "aid",
            "eid",
            "gid",
            "mid",
            "rid",
            "doc",
            "file",
            "upload",
            "asset",
            "record",
            "entry",
            "entity",
            "handle",
            "cursor",
            "slug",
            "checksum",
            "digest",
            "fingerprint",
            "device",
            "org",
            "workspace",
            "project",
            "merchant",
            "member",
            "profile",
            "refresh",
        ]
    )


class RealtimeConfig(BaseModel):
    """Settings governing real-time recording correlation behavior."""

    enabled: bool = True
    prefer_css_and_boundary: bool = True
    detect_client_functions: bool = True
    correlate_cookies: bool = True
    auto_parameterize: bool = True
    parameterization_mode: str = "csv"  # csv | udv
    auto_naming: bool = True
    script_prefix: str = "SCR01"
    transaction_pattern: str = "{tg}_T{nn}"
    sampler_pattern: str = "{tg}_T{nn}_R{seq}"
    remove_filtered_samplers: bool = True
    max_indexed_responses: int = Field(default=1000, ge=10)
    max_response_bytes: int = Field(default=2 * 1024 * 1024, ge=4096)
    min_confidence: float = Field(default=0.80, ge=0.0, le=1.0)


class GroupingConfig(BaseModel):
    """Rules for grouping requests into Transaction Controllers."""

    new_tx_on_html: bool = True
    think_time_gap_ms: int = Field(default=3000, ge=0)


class NamingConfig(BaseModel):
    """Naming patterns for JMeter elements."""

    thread_group_name: str = "SCR01"
    transaction_pattern: str = "T{nn}_{Action}"
    sampler_pattern: str = "{tg}_T{nn}_R{seq}_{path}"
    extractor_pattern: str = "EX_{varName}"
    assertion_pattern: str = "AS_{check}"
    csv_pattern: str = "CSV_{file}"
    timer_pattern: str = "TM_{Action}_ThinkTime"


class ParameterizationConfig(BaseModel):
    """CSV Data Set Config / User Defined Variables settings (mutually exclusive)."""

    mode: str = "csv"  # csv | udv
    csv_filename: str = "data/users.csv"
    sharing_mode: str = "shareMode.all"
    recycle_on_eof: bool = True
    stop_on_eof: bool = False


class JmxConfig(BaseModel):
    """JMeter JMX generation defaults."""

    jmeter_version: str = "5.6.3"
    min_think_time_ms: int = Field(default=0, ge=0)
    round_think_time_ms: int = Field(default=100, ge=1)
    follow_redirects: bool = True
    clear_cookies_each_iteration: bool = True
    clear_cache_each_iteration: bool = True
    default_threads: int = Field(default=1, ge=1)
    default_loops: int = Field(default=1, ge=1)


class ReportingConfig(BaseModel):
    """Reporting and sensitive data masking settings."""

    mask_sensitive: bool = True
    mask_prefix_chars: int = Field(default=3, ge=0)


class CorrelateConfig(BaseModel):
    """Top-level CorrelateIQ configuration."""

    ingestion: IngestionConfig = Field(default_factory=IngestionConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    filters: FilterConfig = Field(default_factory=FilterConfig)
    alignment: AlignmentConfig = Field(default_factory=AlignmentConfig)
    diff: DiffConfig = Field(default_factory=DiffConfig)
    correlation: CorrelationSettings = Field(default_factory=CorrelationSettings)
    realtime: RealtimeConfig = Field(default_factory=RealtimeConfig)
    grouping: GroupingConfig = Field(default_factory=GroupingConfig)
    naming: NamingConfig = Field(default_factory=NamingConfig)
    parameterization: ParameterizationConfig = Field(default_factory=ParameterizationConfig)
    jmx: JmxConfig = Field(default_factory=JmxConfig)
    reporting: ReportingConfig = Field(default_factory=ReportingConfig)
    app_host: str | None = None
    transaction_names: list[str] = Field(default_factory=list)

    @classmethod
    def load(
        cls,
        path: str | Path | None = None,
        overrides: dict[str, Any] | None = None,
    ) -> CorrelateConfig:
        """Load configuration from YAML (or defaults) and apply optional overrides."""
        return load_config(path=path, overrides=overrides)


def load_config(
    path: str | Path | None = None, overrides: dict[str, Any] | None = None
) -> CorrelateConfig:
    """Load configuration from a YAML file (or defaults) and apply optional overrides."""
    data: dict[str, Any] = {}
    if path is not None:
        cfg_path = Path(path)
        if not cfg_path.exists():
            raise FileNotFoundError(f"Config file not found: {cfg_path}")
        loaded = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        if loaded is not None:
            if not isinstance(loaded, dict):
                raise ValueError(f"Config file must define a YAML mapping: {cfg_path}")
            data = loaded
    else:
        default_yaml = Path(__file__).resolve().parent.parent / "config.default.yaml"
        if default_yaml.exists():
            loaded = yaml.safe_load(default_yaml.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded

    if overrides:
        data = _deep_merge(data, overrides)

    return CorrelateConfig.model_validate(data)


def _deep_merge(base: dict[str, Any], updates: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge two dictionaries without mutating inputs."""
    merged: dict[str, Any] = dict(base)
    for key, val in updates.items():
        if isinstance(val, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], val)
        else:
            merged[key] = val
    return merged
