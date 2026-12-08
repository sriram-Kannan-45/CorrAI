"""Incremental real-time dynamic value detection and correlation engine."""

from __future__ import annotations

import base64
import html
import json
import re
from collections import deque
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, quote, quote_plus, urlsplit

from lxml import html as lxml_html
from pydantic import BaseModel, Field

from correlateiq.config import CorrelateConfig
from correlateiq.diff import (
    _STATIC_BOILERPLATE_HEADERS,
    _STATIC_BOILERPLATE_VALUES,
    _extract_raw_kv_fields,
    _flatten_xml_body,
    _infer_path_field_name,
    _unwrap_auth_header,
    flatten_json,
    has_dynamic_value_shape,
    is_date_value,
    is_dynamic_field_name,
    is_likely_user_input_field,
    is_machine_time_or_uuid,
    suggest_client_function,
)
from correlateiq.extractors import (
    _allocate_var_name,
    _replace_value_in_request,
    count_extractor_matches,
    select_and_build_extractor,
    to_snake_var_name,
    validate_extractor,
)
from correlateiq.filters import _compile_url_patterns, evaluate_filter_rule
from correlateiq.model import (
    BodyType,
    Correlation,
    CorrelationStatus,
    ExtractorType,
    FilteredRequest,
    Parameter,
    Request,
    Sample,
    ValueLocation,
)
from correlateiq.naming import Namer, RuleBasedNamer, derive_action_from_path
from correlateiq.parameterize import render_users_csv, to_param_var_name
from correlateiq.rebuild import build_request_from_sample

_COMMON_HTTP_STATUS_STRINGS = frozenset(
    {"200", "201", "202", "204", "301", "302", "303", "304", "307", "308", "400", "401", "403", "404", "500", "502", "503"}  # noqa: E501
)
_TRIVIAL_SHORT_NUMERIC_RE = re.compile(r"^[+-]?\d{1,3}(?:\.\d{1,4})?$")
_PLAIN_LOWER_WORD_RE = re.compile(r"^[a-z][a-z_-]{2,24}$")


def _is_trivial_realtime_literal(val: str) -> bool:
    """Reject simple 1-3 char strings and 1-3 digit numbers (never dynamic correlation targets)."""
    val_s = val.strip()
    if len(val_s) < 4:
        return True
    if val_s.isdigit() and len(val_s) <= 3:
        return True
    if _TRIVIAL_SHORT_NUMERIC_RE.fullmatch(val_s):
        return True
    return False

_SCRIPT_KV_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r'(?:\\?"|\')([A-Za-z0-9_.-]+)(?:\\?"|\')\s*:\s*(?:\\?"|\')([^"\'\\]{3,512})(?:\\?"|\')'
    ),
    re.compile(r'\b([A-Za-z0-9_.$]+)\s*[:=]\s*["\']([^"\']{3,512})["\']'),
    re.compile(r'[?&]([A-Za-z0-9_.-]+)=([^&"\'\s#\\<]{3,512})(?=[&"\'\s#\\<]|$)'),
    re.compile(r'(?:^|[\s;,&])([A-Za-z0-9_.-]+)\s*[:=]\s*([^\s;,&"\']{3,512})(?=$|[\s;,&"\'])'),
)

_HTML_TEXT_TAGS = frozenset(
    {
        "span",
        "div",
        "td",
        "th",
        "p",
        "label",
        "code",
        "strong",
        "b",
        "em",
        "a",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "li",
        "option",
        "textarea",
        "button",
    }
)

_BOILERPLATE_RESP_HEADERS = frozenset(
    {
        "content-type",
        "content-length",
        "connection",
        "server",
        "date",
        "cache-control",
        "pragma",
        "expires",
        "vary",
        "allow",
        "transfer-encoding",
        "strict-transport-security",
        "x-content-type-options",
        "x-frame-options",
        "x-xss-protection",
        "referrer-policy",
        "content-security-policy",
        "accept-ranges",
        "age",
        "via",
    }
)


class LiveSamplePayload(BaseModel):
    """Real-time HTTP sample telemetry captured from JMeter ProxyControl."""

    sample_id: str
    seq: int = 0
    ts: int = 0
    t: int = 0
    label: str = ""
    rc: str = ""
    rm: str = ""
    thread_name: str = ""
    success: bool = True
    url: str = ""
    method: str = ""
    query_string: str = ""
    request_header_raw: str = ""
    response_header_raw: str = ""
    response_data: str = ""
    cookies: str = ""
    sampler_data: str = ""
    has_cookie_manager: bool = True
    filtered_by_jmeter: bool = False
    disabled_redirect_hop: bool = False
    parent_sample_id: str | None = None
    subresults: list[LiveSamplePayload] = Field(default_factory=list)


class ExtractorSpec(BaseModel):
    """Concrete JMeter extractor creation instruction sent back to JMeter plugin."""

    correlation_id: str
    source_sample_id: str
    extractor_name: str
    extractor_type: ExtractorType
    var_name: str
    expression: str
    css_attribute: str = ""
    left_boundary: str = ""
    right_boundary: str = ""
    match_number: int = 1
    match_count: int | None = None
    default_value: str = ""
    scope_target: str = "body"
    scope_all_subsamples: bool = False
    comment: str = ""
    confidence: float = 0.0
    reason: str = ""


class ReplacementSpec(BaseModel):
    """Concrete replacement instruction for a downstream JMeter sampler/header."""

    correlation_id: str
    target_sample_id: str
    location: str  # path | query | body_json | body_form | body_raw | header | cookie
    field_name: str
    field_path: str
    literal_value: str
    encoded_variants: list[str] = Field(default_factory=list)
    replacement: str
    is_client_function: bool = False
    is_parameter: bool = False
    reason: str = ""


class EndpointDefaultsSpec(BaseModel):
    """Default endpoint metadata for HTTP Request Defaults & UDVs."""

    protocol: str = ""
    host: str = ""
    port: str = ""
    matches_default: bool = True


class SampleAnalysisResponse(BaseModel):
    """Incremental analysis output returned by Python for each recorded sample."""

    type: str = "sample_result"
    sample_id: str
    kept: bool = True
    filter_rule: str = ""
    filter_reason: str = ""
    attached_to_parent_id: str | None = None
    add_extractors: list[ExtractorSpec] = Field(default_factory=list)
    replacements: list[ReplacementSpec] = Field(default_factory=list)
    correlations: list[Correlation] = Field(default_factory=list)
    parameters: list[Parameter] = Field(default_factory=list)
    endpoint_defaults: EndpointDefaultsSpec | None = None
    sampler_action: str = ""
    sampler_path_slug: str = ""
    users_csv: str = ""
    warnings: list[str] = Field(default_factory=list)
    latency_ms: float = 0.0


@dataclass(frozen=True)
class IndexedSourceEntry:
    """One structured response value indexed for O(1) lookup by future requests."""

    request_index: int
    sample_id: str
    sample_label: str
    structure: str  # json | xml | html_input | html_attr | html_text | header | script_kv
    scope_target: str  # body | headers
    raw_value: str
    json_path: str = ""
    header_name: str = ""
    attr_name: str = ""
    input_name: str = ""
    context_snippet: str = ""
    priority: int = 50


def _snippet_around(text: str, needle: str, radius: int = 45) -> str:
    idx = text.find(needle)
    if idx < 0:
        return ""
    start = max(0, idx - radius)
    end = min(len(text), idx + len(needle) + radius)
    return text[start:end].replace("\r", " ").replace("\n", " ")


def _is_boilerplate_resp_header(name: str) -> bool:
    hl = name.strip().lower()
    return hl in _BOILERPLATE_RESP_HEADERS or hl.startswith("access-control-")


def _encode_lookup_variants(val: str, allowed: list[str]) -> list[tuple[str, str]]:
    variants: list[tuple[str, str]] = []
    seen: set[str] = set()

    def _add(enc: str, item: str) -> None:
        if item and item not in seen:
            seen.add(item)
            variants.append((enc, item))

    if "raw" in allowed:
        _add("raw", val)
    if "url" in allowed:
        _add("url", quote(val, safe=""))
        _add("url", quote_plus(val))
    if "html" in allowed:
        _add("html", html.escape(val, quote=True))
    if "base64" in allowed and len(val) >= 4:
        _add("base64", base64.b64encode(val.encode("utf-8")).decode("ascii"))
    return variants


class ResponseSourceIndex:
    """Fast incremental inverted index over kept server responses."""

    def __init__(self, *, max_responses: int = 1000, max_response_bytes: int = 2 * 1024 * 1024):
        self._max_responses = max_responses
        self._max_response_bytes = max_response_bytes
        self._by_value: dict[str, list[IndexedSourceEntry]] = {}
        self._response_order: deque[tuple[int, set[str]]] = deque()
        self._requests_by_index: dict[int, Request] = {}
        self._sample_ids_by_index: dict[int, str] = {}

    def get_request(self, req_index: int) -> Request | None:
        return self._requests_by_index.get(req_index)

    def get_sample_id(self, req_index: int) -> str:
        return self._sample_ids_by_index.get(req_index, "")

    def _evict_oldest_if_needed(self) -> None:
        while len(self._response_order) >= self._max_responses:
            old_idx, keys = self._response_order.popleft()
            for key in keys:
                entries = self._by_value.get(key)
                if not entries:
                    continue
                kept_entries = [e for e in entries if e.request_index != old_idx]
                if kept_entries:
                    self._by_value[key] = kept_entries
                else:
                    del self._by_value[key]
            self._requests_by_index.pop(old_idx, None)
            self._sample_ids_by_index.pop(old_idx, None)

    def index_response(self, req: Request, sample_id: str) -> None:
        """Parse a single response once and index all structured tokens in O(response_size)."""
        self._evict_oldest_if_needed()
        self._requests_by_index[req.index] = req
        self._sample_ids_by_index[req.index] = sample_id

        added_keys: set[str] = set()
        seen_local: set[tuple[str, str, str, str]] = set()

        def _add_entry(entry: IndexedSourceEntry) -> None:
            val = entry.raw_value
            if not val or len(val) > 2048:
                return
            val_s = val.strip()
            if _is_trivial_realtime_literal(val_s):
                return
            if val_s.lower() in _STATIC_BOILERPLATE_VALUES:
                return
            dedup = (entry.structure, entry.json_path or entry.header_name or entry.input_name, val, entry.attr_name)  # noqa: E501
            if dedup in seen_local:
                return
            seen_local.add(dedup)
            self._by_value.setdefault(val, []).append(entry)
            added_keys.add(val)

        # 1. Response headers (Set-Cookie, Location, Authorization, X-*, etc.)
        for hname, hval in req.response_headers.items():
            if _is_boilerplate_resp_header(hname):
                continue
            hl = hname.lower()
            for part in hval.splitlines():
                line = part.strip()
                if not line:
                    continue
                if hl == "set-cookie":
                    cookie_part = line.split(";", 1)[0].strip()
                    if "=" in cookie_part:
                        ck_name, ck_val = cookie_part.split("=", 1)
                        _add_entry(
                            IndexedSourceEntry(
                                request_index=req.index,
                                sample_id=sample_id,
                                sample_label=req.label,
                                structure="header",
                                scope_target="headers",
                                raw_value=ck_val.strip(),
                                header_name=hname,
                                input_name=ck_name.strip(),
                                context_snippet=f"{hname}: {line}",
                                priority=92,
                            )
                        )
                elif hl == "location":
                    parsed_loc = urlsplit(line)
                    for qk, qv in parse_qsl(parsed_loc.query, keep_blank_values=True):
                        _add_entry(
                            IndexedSourceEntry(
                                request_index=req.index,
                                sample_id=sample_id,
                                sample_label=req.label,
                                structure="header",
                                scope_target="headers",
                                raw_value=qv,
                                header_name=hname,
                                input_name=qk,
                                context_snippet=f"{hname}: {line}",
                                priority=94,
                            )
                        )
                    for seg in parsed_loc.path.split("/"):
                        if seg and (seg.isdigit() or has_dynamic_value_shape(seg)):
                            _add_entry(
                                IndexedSourceEntry(
                                    request_index=req.index,
                                    sample_id=sample_id,
                                    sample_label=req.label,
                                    structure="header",
                                    scope_target="headers",
                                    raw_value=seg,
                                    header_name=hname,
                                    context_snippet=f"{hname}: {line}",
                                    priority=82,
                                )
                            )
                else:
                    _, _, unwrapped, _ = _unwrap_auth_header(hname, line, line)
                    _add_entry(
                        IndexedSourceEntry(
                            request_index=req.index,
                            sample_id=sample_id,
                            sample_label=req.label,
                            structure="header",
                            scope_target="headers",
                            raw_value=unwrapped,
                            header_name=hname,
                            input_name=hname,
                            context_snippet=f"{hname}: {line}",
                            priority=90,
                        )
                    )

        body = req.response_data or ""
        if not body or len(body.encode("utf-8", errors="ignore")) > self._max_response_bytes:
            self._response_order.append((req.index, added_keys))
            return

        stripped = body.lstrip()

        # 2. JSON body
        if stripped.startswith(("{", "[")):
            try:
                parsed_json = json.loads(stripped)
            except json.JSONDecodeError:
                parsed_json = None
            if parsed_json is not None:
                for jpath, fname, jval in flatten_json(parsed_json):
                    _add_entry(
                        IndexedSourceEntry(
                            request_index=req.index,
                            sample_id=sample_id,
                            sample_label=req.label,
                            structure="json",
                            scope_target="body",
                            raw_value=jval,
                            json_path=jpath,
                            input_name=fname,
                            context_snippet=_snippet_around(body, jval),
                            priority=98,
                        )
                    )
                self._response_order.append((req.index, added_keys))
                return

        # 3. XML body (non-HTML)
        head_lower = stripped[:400].lower()
        is_html_doc = "<html" in head_lower or "<!doctype html" in head_lower
        if stripped.startswith("<") and not is_html_doc:
            for xpath, fname, xval in _flatten_xml_body(body):
                _add_entry(
                    IndexedSourceEntry(
                        request_index=req.index,
                        sample_id=sample_id,
                        sample_label=req.label,
                        structure="xml",
                        scope_target="body",
                        raw_value=xval,
                        json_path=xpath,
                        input_name=fname,
                        context_snippet=_snippet_around(body, xval),
                        priority=95,
                    )
                )

        # 4. HTML body (inputs, attributes, embedded URLs, compact text elements)
        if "<" in stripped:
            try:
                doc = lxml_html.fromstring(body)
            except Exception:
                doc = None
            if doc is not None:
                for el in doc.iter():
                    tag = str(el.tag).lower()
                    if tag in {"script", "style"}:
                        continue
                    el_name = el.get("name") or el.get("id") or ""
                    if tag == "input" and el.get("value"):
                        val = str(el.get("value"))
                        _add_entry(
                            IndexedSourceEntry(
                                request_index=req.index,
                                sample_id=sample_id,
                                sample_label=req.label,
                                structure="html_input",
                                scope_target="body",
                                raw_value=val,
                                input_name=el_name,
                                attr_name="value",
                                context_snippet=_snippet_around(body, val),
                                priority=97,
                            )
                        )
                    for attr, aval in el.attrib.items():
                        if not aval:
                            continue
                        if attr in {"href", "action", "src", "content"} and "?" in aval:
                            for qk, qv in parse_qsl(urlsplit(aval).query, keep_blank_values=True):
                                _add_entry(
                                    IndexedSourceEntry(
                                        request_index=req.index,
                                        sample_id=sample_id,
                                        sample_label=req.label,
                                        structure="html_attr",
                                        scope_target="body",
                                        raw_value=qv,
                                        input_name=qk,
                                        attr_name=attr,
                                        context_snippet=_snippet_around(body, qv),
                                        priority=93,
                                    )
                                )
                        elif (
                            attr not in {"class", "style", "type"}
                            and (el_name or attr.startswith("data-") or attr == "content")
                            and not (tag == "input" and attr == "value")
                        ):
                            _add_entry(
                                IndexedSourceEntry(
                                    request_index=req.index,
                                    sample_id=sample_id,
                                    sample_label=req.label,
                                    structure="html_attr",
                                    scope_target="body",
                                    raw_value=str(aval),
                                    input_name=el_name or attr,
                                    attr_name=attr,
                                    context_snippet=_snippet_around(body, str(aval)),
                                    priority=89,
                                )
                            )
                    if tag in _HTML_TEXT_TAGS and len(el) == 0:
                        txt = " ".join("".join(el.itertext()).split())
                        if 3 <= len(txt) <= 256 and (el_name or el.get("class") or tag in {"code", "td", "span"}):  # noqa: E501
                            _add_entry(
                                IndexedSourceEntry(
                                    request_index=req.index,
                                    sample_id=sample_id,
                                    sample_label=req.label,
                                    structure="html_text",
                                    scope_target="body",
                                    raw_value=txt,
                                    input_name=el_name or tag,
                                    attr_name="",
                                    context_snippet=_snippet_around(body, txt),
                                    priority=86,
                                )
                            )

        # 5. Inline <script> JS / embedded JSON / KV lines (avoid re-matching HTML tag attributes)
        kv_targets: list[str]
        if "<" in stripped:
            kv_targets = re.findall(r"<script\b[^>]*>(.*?)</script>", body, re.I | re.S)
            if not kv_targets and not is_html_doc:
                kv_targets = [body]
        else:
            kv_targets = [body]

        for kv_text in kv_targets:
            for pat in _SCRIPT_KV_PATTERNS:
                for m in pat.finditer(kv_text):
                    key_name = m.group(1).rsplit(".", 1)[-1]
                    val = m.group(2).strip()
                    if val:
                        _add_entry(
                            IndexedSourceEntry(
                                request_index=req.index,
                                sample_id=sample_id,
                                sample_label=req.label,
                                structure="script_kv",
                                scope_target="body",
                                raw_value=val,
                                input_name=key_name,
                                context_snippet=_snippet_around(kv_text, val),
                                priority=88,
                            )
                        )

        self._response_order.append((req.index, added_keys))

    def lookup(
        self,
        value: str,
        current_req_index: int,
        allowed_encodings: list[str],
    ) -> tuple[IndexedSourceEntry, str, str] | None:
        """Find nearest earlier response entry matching `value` (or encoded variant) in O(1)."""
        best: tuple[IndexedSourceEntry, str, str] | None = None
        for enc, enc_val in _encode_lookup_variants(value, allowed_encodings):
            entries = self._by_value.get(enc_val)
            if not entries:
                continue
            # Entries are appended chronologically; scan all entries at the nearest earlier request
            best_req_for_enc: int | None = None
            for entry in reversed(entries):
                if entry.request_index >= current_req_index:
                    continue
                if best_req_for_enc is None:
                    best_req_for_enc = entry.request_index
                elif entry.request_index < best_req_for_enc:
                    break
                if best is None:
                    best = (entry, enc, enc_val)
                else:
                    prev_entry = best[0]
                    if entry.request_index > prev_entry.request_index or (
                        entry.request_index == prev_entry.request_index
                        and entry.priority > prev_entry.priority
                    ):
                        best = (entry, enc, enc_val)
        return best


def _sample_from_payload(payload: LiveSamplePayload, index: int) -> Sample:
    return Sample(
        index=index,
        tag="httpSample",
        ts=payload.ts,
        t=payload.t,
        label=payload.label,
        rc=payload.rc,
        rm=payload.rm,
        thread_name=payload.thread_name,
        success=payload.success,
        url=payload.url,
        method=payload.method,
        query_string=payload.query_string,
        request_header_raw=payload.request_header_raw,
        response_header_raw=payload.response_header_raw,
        response_data=payload.response_data,
        cookies=payload.cookies,
        sampler_data=payload.sampler_data,
        subresults=[_sample_from_payload(sub, i) for i, sub in enumerate(payload.subresults)],
    )


def _extract_request_candidates(
    req: Request,
    *,
    correlate_cookies: bool = True,
) -> list[tuple[ValueLocation, str, str, str]]:
    """Collect candidate dynamic field tuples `(location, field_name, field_path, value)`."""
    candidates: list[tuple[ValueLocation, str, str, str]] = []

    # 1. Path segments (skip plain lowercase route nouns)
    segs = [s for s in req.path.split("/") if s]
    for idx, seg in enumerate(segs):
        if seg.isalpha() and seg.islower() and len(seg) < 12:
            continue
        fname = _infer_path_field_name(segs, idx)
        candidates.append((ValueLocation.PATH, fname, f"path[{idx}]", seg))

    # 2. Query params
    q_counts: dict[str, int] = {}
    for k, v in req.query_params:
        occ = q_counts.get(k, 0)
        q_counts[k] = occ + 1
        fpath = k if occ == 0 else f"{k}[{occ}]"
        candidates.append((ValueLocation.QUERY, k, f"query.{fpath}", v))

    # 3. Body fields
    if req.body_type == BodyType.JSON and req.body:
        try:
            parsed = json.loads(req.body)
        except json.JSONDecodeError:
            parsed = None
        if parsed is not None:
            for jpath, fname, val in flatten_json(parsed):
                candidates.append((ValueLocation.BODY_JSON, fname, jpath, val))
    elif req.body_type == BodyType.FORM_URLENCODED:
        f_counts: dict[str, int] = {}
        for k, v in req.form_params:
            occ = f_counts.get(k, 0)
            f_counts[k] = occ + 1
            fpath = k if occ == 0 else f"{k}[{occ}]"
            candidates.append((ValueLocation.BODY_FORM, k, f"form.{fpath}", v))
    elif req.body_type == BodyType.XML and req.body:
        for xpath, fname, val in _flatten_xml_body(req.body):
            candidates.append((ValueLocation.BODY_RAW, fname, xpath, val))
    elif req.body:
        for fname, fpath, val in _extract_raw_kv_fields(req):
            candidates.append((ValueLocation.BODY_RAW, fname, fpath, val))

    # 4. Functional headers (unwrapping Bearer / Token schemes)
    for hk, hv in req.request_headers.items():
        hk_l = hk.lower()
        if hk_l in _STATIC_BOILERPLATE_HEADERS or hk_l.startswith(("sec-fetch-", "sec-ch-ua")):
            continue
        h_fname, h_fpath, unwrapped, _ = _unwrap_auth_header(hk, hv, hv)
        candidates.append((ValueLocation.HEADER, h_fname, h_fpath, unwrapped))

    # 5. Request Cookie header values (for JS-set cookies or non-CookieManager setups)
    if correlate_cookies:
        for ck_name, ck_val in req.cookies_kv:
            candidates.append((ValueLocation.HEADER, ck_name, f"cookie.{ck_name}", ck_val))

    return candidates


def _is_high_signal_realtime_match(
    loc: ValueLocation,
    field_name: str,
    val: str,
    entry: IndexedSourceEntry,
    config: CorrelateConfig,
) -> bool:
    """False-positive guard for single-run real-time correlation."""
    val_s = val.strip()
    val_l = val_s.lower()
    if _is_trivial_realtime_literal(val_s):
        return False
    if val_l in {v.lower() for v in config.diff.ignore_values}:
        return False
    if val_l in _STATIC_BOILERPLATE_VALUES:
        return False
    if val_s in _COMMON_HTTP_STATUS_STRINGS:
        return False

    if (
        is_likely_user_input_field(field_name)
        and entry.structure not in {"html_input", "header"}
        and not is_machine_time_or_uuid(val_s, field_name)
    ):
        return False

    pats = config.correlation.dynamic_field_patterns
    src_hint = entry.json_path.rsplit(".", 1)[-1] if entry.json_path else entry.input_name

    if entry.structure == "header" or loc == ValueLocation.HEADER:
        if _PLAIN_LOWER_WORD_RE.fullmatch(val_s) and not (
            is_dynamic_field_name(field_name, pats)
            or (src_hint and is_dynamic_field_name(src_hint, pats))
            or entry.header_name.lower() in {"authorization", "set-cookie"}
        ):
            return False
        return True

    if (
        is_dynamic_field_name(field_name, pats)
        or (src_hint and is_dynamic_field_name(src_hint, pats))
        or has_dynamic_value_shape(val_s, loc, field_name)
        or is_date_value(val_s) is not None
    ):
        return True
    return False


class RealTimeSession:
    """Stateful incremental correlation engine for a single live JMeter recording."""

    def __init__(self, config: CorrelateConfig | None = None) -> None:
        self.config = config or CorrelateConfig.load()
        self.namer: Namer = RuleBasedNamer(self.config.naming)
        self._compiled_url_rx = _compile_url_patterns(self.config.filters.exclude_url_regex)
        self._active_include_hosts = [h for h in self.config.filters.include_hosts if h.strip()]
        self._excluded_methods = {
            m.strip().upper() for m in self.config.filters.exclude_methods if m.strip()
        }
        self._index = ResponseSourceIndex(
            max_responses=self.config.realtime.max_indexed_responses,
            max_response_bytes=self.config.realtime.max_response_bytes,
        )
        self._kept_requests: list[Request] = []
        self._filtered_requests: list[FilteredRequest] = []
        self._sample_id_to_req_idx: dict[str, int] = {}
        self._req_idx_to_sample_id: dict[int, str] = {}
        self._used_var_names: set[str] = set()
        self._correlations_by_key: dict[tuple[int, str, str, str], Correlation] = {}
        self._correlations_ordered: list[Correlation] = []
        self._client_fn_by_key: dict[tuple[str, str, str], Correlation] = {}
        self._parameters_by_key: dict[tuple[str, str], Parameter] = {}
        self._parameters_ordered: list[Parameter] = []
        self._used_param_names: set[str] = set()
        self._default_protocol: str | None = None
        self._default_host: str | None = None
        self._default_port: int | None = None
        self._prev_end_ts: int | None = None
        self._raw_sample_counter = 0

    @property
    def correlations(self) -> list[Correlation]:
        return list(self._correlations_ordered)

    @property
    def parameters(self) -> list[Parameter]:
        return list(self._parameters_ordered)

    @property
    def kept_requests(self) -> list[Request]:
        return list(self._kept_requests)

    @property
    def filtered_requests(self) -> list[FilteredRequest]:
        return list(self._filtered_requests)

    def _replace_ordered_param(self, updated: Parameter) -> None:
        for i, item in enumerate(self._parameters_ordered):
            if item.id == updated.id:
                self._parameters_ordered[i] = updated
                return

    @staticmethod
    def _derive_sampler_slug(working_req: Request) -> str:
        path = working_req.path or "/"
        parts: list[str] = []
        for seg in path.split("/"):
            if not seg:
                continue
            if "${" in seg or seg.isdigit():
                continue
            cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", seg).strip("_").lower()
            if cleaned:
                parts.append(cleaned)
        slug = "_".join(parts[:3]) if parts else "home"
        return slug[:28].strip("_") or "home"

    def _next_think_time(self, ts: int) -> int:
        if self._prev_end_ts is None:
            return 0
        return max(0, ts - self._prev_end_ts)

    def _build_encoded_variants(self, raw_val: str) -> list[str]:
        variants = [raw_val]
        for v in (quote(raw_val, safe=""), quote_plus(raw_val)):
            if v != raw_val and v not in variants:
                variants.append(v)
        return variants

    def _is_managed_cookie_only(
        self,
        *,
        field_path: str,
        entry: IndexedSourceEntry,
        payload: LiveSamplePayload,
    ) -> bool:
        """Skip Set-Cookie -> Cookie correlations when JMeter CookieManager already manages them."""
        return (
            field_path.startswith("cookie.")
            and entry.header_name.lower() == "set-cookie"
            and payload.has_cookie_manager
        )

    def process_sample(self, payload: LiveSamplePayload) -> SampleAnalysisResponse:
        """Analyze one live HTTP request/response pair incrementally in real time."""
        import time

        t0 = time.perf_counter()

        # Disabled redirect hop following an enabled 3xx sampler: attach response to parent
        if payload.disabled_redirect_hop and payload.parent_sample_id:
            parent_idx = self._sample_id_to_req_idx.get(payload.parent_sample_id)
            if parent_idx is not None:
                parent_req = self._index.get_request(parent_idx)
                if parent_req is not None and payload.response_data:
                    hop_sample = _sample_from_payload(payload, index=parent_idx)
                    hop_req = build_request_from_sample(hop_sample, index=parent_idx)
                    if hop_req is not None:
                        merged_headers = dict(parent_req.response_headers)
                        for hk, hv in hop_req.response_headers.items():
                            if hk not in merged_headers:
                                merged_headers[hk] = hv
                        updated_parent = parent_req.model_copy(
                            update={
                                "response_data": hop_req.response_data or parent_req.response_data,
                                "response_headers": merged_headers,
                                "is_redirect_chain": True,
                                "redirect_count": parent_req.redirect_count + 1,
                            }
                        )
                        self._kept_requests[parent_idx] = updated_parent
                        self._index.index_response(
                            hop_req.model_copy(
                                update={
                                    "index": parent_idx,
                                    "label": parent_req.label,
                                    "is_redirect_chain": True,
                                    "redirect_count": updated_parent.redirect_count,
                                }
                            ),
                            payload.parent_sample_id,
                        )
                        self._index._requests_by_index[parent_idx] = updated_parent
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                return SampleAnalysisResponse(
                    sample_id=payload.sample_id,
                    kept=False,
                    filter_rule="redirect_hop",
                    filter_reason="Merged disabled redirect-hop response into parent sampler.",
                    attached_to_parent_id=payload.parent_sample_id,
                    latency_ms=round(elapsed_ms, 3),
                )

        if payload.filtered_by_jmeter:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return SampleAnalysisResponse(
                sample_id=payload.sample_id,
                kept=False,
                filter_rule="jmeter_recorder_filter",
                filter_reason="Sample filtered by JMeter HTTP(S) Test Script Recorder.",
                latency_ms=round(elapsed_ms, 3),
            )

        raw_idx = self._raw_sample_counter
        self._raw_sample_counter += 1
        sample_obj = _sample_from_payload(payload, index=raw_idx)
        think_ms = self._next_think_time(sample_obj.ts)
        rebuilt = build_request_from_sample(
            sample_obj, run_id=1, index=raw_idx, think_time_ms=think_ms
        )
        if rebuilt is None:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return SampleAnalysisResponse(
                sample_id=payload.sample_id,
                kept=False,
                filter_rule="non_http_sample",
                filter_reason="Sample has no HTTP/HTTPS URL.",
                latency_ms=round(elapsed_ms, 3),
            )

        filter_hit = evaluate_filter_rule(
            rebuilt,
            self.config.filters,
            compiled_regexes=self._compiled_url_rx,
            active_include_hosts=self._active_include_hosts,
            excluded_methods=self._excluded_methods,
        )
        if filter_hit is not None:
            rule, reason = filter_hit
            self._filtered_requests.append(
                FilteredRequest(request=rebuilt, rule=rule, reason=reason)
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return SampleAnalysisResponse(
                sample_id=payload.sample_id,
                kept=False,
                filter_rule=rule,
                filter_reason=reason,
                latency_ms=round(elapsed_ms, 3),
            )

        req_idx = len(self._kept_requests)
        req = rebuilt.model_copy(update={"index": req_idx})
        self._kept_requests.append(req)
        self._sample_id_to_req_idx[payload.sample_id] = req_idx
        self._req_idx_to_sample_id[req_idx] = payload.sample_id
        self._prev_end_ts = sample_obj.ts + sample_obj.t

        add_extractors: list[ExtractorSpec] = []
        replacements: list[ReplacementSpec] = []
        new_or_updated_corrs: list[Correlation] = []
        warnings: list[str] = []

        ignore_set = {v.lower() for v in self.config.diff.ignore_values}
        patterns = self.config.correlation.dynamic_field_patterns
        encodings = self.config.correlation.check_encodings

        seen_req_items: set[tuple[ValueLocation, str, str]] = set()
        candidates = _extract_request_candidates(
            req, correlate_cookies=self.config.realtime.correlate_cookies
        )

        working_req = req
        for loc, fname, fpath, raw_val in candidates:
            val_s = raw_val.strip()
            if not val_s or "${" in val_s:
                continue
            if val_s.lower() in ignore_set or val_s.lower() in _STATIC_BOILERPLATE_VALUES:
                continue
            dedup_key = (loc, fpath, raw_val)
            if dedup_key in seen_req_items:
                continue
            seen_req_items.add(dedup_key)

            is_dyn_name = is_dynamic_field_name(fname, patterns)
            min_len = max(4, self.config.diff.min_value_length)
            trivial_literal = _is_trivial_realtime_literal(val_s)

            # 1. Server-sourced lookup across earlier indexed responses (O(1))
            lookup_hit = (
                None
                if trivial_literal
                else self._index.lookup(raw_val, req_idx, encodings)
            )
            if lookup_hit is not None:
                entry, matched_enc, enc_val = lookup_hit
                if len(val_s) < min_len and not (
                    len(val_s) >= 4
                    and (is_dyn_name or entry.structure in {"html_input", "header"})
                ):
                    continue
                if self._is_managed_cookie_only(
                    field_path=fpath, entry=entry, payload=payload
                ):
                    continue
                if not _is_high_signal_realtime_match(loc, fname, raw_val, entry, self.config):
                    continue

                anchor = (
                    entry.json_path
                    or entry.header_name
                    or entry.input_name
                    or entry.attr_name
                    or fname
                )
                corr_key = (entry.request_index, entry.structure, anchor, raw_val)
                existing_corr = self._correlations_by_key.get(corr_key)

                if existing_corr is not None:
                    if req_idx not in existing_corr.used_in_requests:
                        updated_used = sorted([*existing_corr.used_in_requests, req_idx])
                        existing_corr = existing_corr.model_copy(
                            update={"used_in_requests": updated_used}
                        )
                        self._correlations_by_key[corr_key] = existing_corr
                        self._replace_ordered_corr(existing_corr)
                        new_or_updated_corrs.append(existing_corr)
                    replacement_expr = f"${{{existing_corr.var_name}}}"
                    replacements.append(
                        ReplacementSpec(
                            correlation_id=existing_corr.id,
                            target_sample_id=payload.sample_id,
                            location="cookie" if fpath.startswith("cookie.") else loc.value,
                            field_name=fname,
                            field_path=fpath,
                            literal_value=raw_val,
                            encoded_variants=self._build_encoded_variants(raw_val),
                            replacement=replacement_expr,
                            reason=existing_corr.reason,
                        )
                    )
                    working_req = _replace_value_in_request(
                        working_req, raw_val, replacement_expr, location_hint=loc
                    )
                    continue

                src_req = self._index.get_request(entry.request_index)
                if src_req is None:
                    continue

                raw_name_hint = (
                    entry.json_path.rsplit(".", 1)[-1]
                    if entry.structure == "json" and entry.json_path
                    else (
                        entry.input_name
                        if entry.structure in {"html_input", "html_text", "xml", "script_kv"}
                        and entry.input_name
                        else fname
                    )
                )
                var_name = _allocate_var_name(
                    to_snake_var_name(raw_name_hint), self._used_var_names
                )
                default_val = f"NOT_FOUND_{var_name}"

                (
                    extractor_type,
                    expression,
                    match_number,
                    css_attr,
                    left_bnd,
                    right_bnd,
                ) = select_and_build_extractor(
                    structure=entry.structure,
                    scope_target=entry.scope_target,
                    json_path=entry.json_path,
                    header_name=entry.header_name,
                    input_name=entry.input_name,
                    attr_name=entry.attr_name,
                    src_r1=src_req,
                    src_r2=src_req,
                    expected_val1=enc_val,
                    expected_val2=enc_val,
                    prefer_css_and_boundary=self.config.realtime.prefer_css_and_boundary,
                )

                validated = validate_extractor(
                    extractor_type=extractor_type,
                    expression=expression,
                    match_number=match_number,
                    scope_target=entry.scope_target,
                    source_req1=src_req,
                    source_req2=src_req,
                    expected_run1=enc_val,
                    expected_run2=enc_val,
                    css_attribute=css_attr,
                    left_boundary=left_bnd,
                    right_boundary=right_bnd,
                )
                if not validated:
                    warnings.append(
                        f"Skipped unvalidated extractor candidate '{var_name}' from {src_req.path}"
                    )
                    continue

                mc1, _ = count_extractor_matches(
                    extractor_type=extractor_type,
                    expression=expression,
                    scope_target=entry.scope_target,
                    source_req1=src_req,
                    source_req2=None,
                    css_attribute=css_attr,
                    left_boundary=left_bnd,
                    right_boundary=right_bnd,
                )

                conf = round(entry.priority / 100.0, 2)
                if conf < self.config.realtime.min_confidence:
                    continue

                corr_id = f"rt_corr_{len(self._correlations_ordered)}"
                reason = (
                    f"Real-time match in earlier response [{entry.request_index}] "
                    f"{src_req.method} {src_req.path} ({entry.structure}, {matched_enc})"
                )
                corr = Correlation(
                    id=corr_id,
                    var_name=var_name,
                    correlation_type="correlation",
                    source_request_index=entry.request_index,
                    source_request_label=entry.sample_label,
                    extractor_type=extractor_type,
                    expression=expression,
                    css_attribute=css_attr,
                    left_boundary=left_bnd,
                    right_boundary=right_bnd,
                    scope_all_subsamples=src_req.is_redirect_chain,
                    match_number=match_number,
                    match_count_run1=mc1,
                    match_count_run2=mc1,
                    default_value=default_val,
                    scope_target=entry.scope_target,
                    encoding=matched_enc,
                    sample_run1=raw_val,
                    sample_run2=raw_val,
                    used_in_requests=[req_idx],
                    confidence=conf,
                    validated=True,
                    status=CorrelationStatus.APPROVED,
                    reason=reason,
                    context_snippet=entry.context_snippet,
                )
                self._correlations_by_key[corr_key] = corr
                self._correlations_ordered.append(corr)
                new_or_updated_corrs.append(corr)

                ext_name = self.namer.name_extractor(var_name)
                comment = (
                    f"CorrelateIQ Real-Time | Var: ${{{var_name}}} | Scope: {entry.scope_target} "
                    f"| Match No.: {match_number}"
                    + (f" | Match Count: {mc1}" if mc1 is not None else "")
                )
                add_extractors.append(
                    ExtractorSpec(
                        correlation_id=corr_id,
                        source_sample_id=entry.sample_id,
                        extractor_name=ext_name,
                        extractor_type=extractor_type,
                        var_name=var_name,
                        expression=expression,
                        css_attribute=css_attr,
                        left_boundary=left_bnd,
                        right_boundary=right_bnd,
                        match_number=match_number,
                        match_count=mc1,
                        default_value=default_val,
                        scope_target=entry.scope_target,
                        scope_all_subsamples=src_req.is_redirect_chain,
                        comment=comment,
                        confidence=conf,
                        reason=reason,
                    )
                )

                replacement_expr = f"${{{var_name}}}"
                replacements.append(
                    ReplacementSpec(
                        correlation_id=corr_id,
                        target_sample_id=payload.sample_id,
                        location="cookie" if fpath.startswith("cookie.") else loc.value,
                        field_name=fname,
                        field_path=fpath,
                        literal_value=raw_val,
                        encoded_variants=self._build_encoded_variants(raw_val),
                        replacement=replacement_expr,
                        reason=reason,
                    )
                )
                working_req = _replace_value_in_request(
                    working_req, raw_val, replacement_expr, location_hint=loc
                )
                continue

            # 2. Client-generated function fallback (timestamps, dates, UUIDs)
            if (
                self.config.realtime.detect_client_functions
                and not trivial_literal
                and len(val_s) >= min_len
                and not fpath.startswith("cookie.")
                and not (
                    loc in {ValueLocation.QUERY, ValueLocation.BODY_JSON, ValueLocation.BODY_FORM}
                    and is_likely_user_input_field(fname)
                    and not is_machine_time_or_uuid(val_s, fname)
                )
            ):
                fn_hint = suggest_client_function(
                    raw_val, raw_val, allow_same_value_dates=True, field_name=fname
                )
                if fn_hint is not None:
                    fn_expr, fn_reason = fn_hint
                    base = to_snake_var_name(fname)
                    fn_key = (base, fn_expr, raw_val)
                    fn_corr = self._client_fn_by_key.get(fn_key)
                    if fn_corr is None:
                        var_name = _allocate_var_name(base, self._used_var_names)
                        corr_id = f"rt_func_{len(self._correlations_ordered)}"
                        fn_corr = Correlation(
                            id=corr_id,
                            var_name=var_name,
                            correlation_type="function",
                            source_request_index=None,
                            source_request_label="",
                            extractor_type=None,
                            expression=fn_expr,
                            sample_run1=raw_val,
                            sample_run2=raw_val,
                            used_in_requests=[req_idx],
                            confidence=0.92,
                            validated=True,
                            status=CorrelationStatus.APPROVED,
                            reason=f"{fn_reason} (real-time).",
                            suggested_function=fn_expr,
                        )
                        self._client_fn_by_key[fn_key] = fn_corr
                        self._correlations_ordered.append(fn_corr)
                    elif req_idx not in fn_corr.used_in_requests:
                        new_used = sorted([*fn_corr.used_in_requests, req_idx])
                        fn_corr = fn_corr.model_copy(update={"used_in_requests": new_used})
                        self._client_fn_by_key[fn_key] = fn_corr
                        self._replace_ordered_corr(fn_corr)
                    new_or_updated_corrs.append(fn_corr)
                    replacements.append(
                        ReplacementSpec(
                            correlation_id=fn_corr.id,
                            target_sample_id=payload.sample_id,
                            location=loc.value,
                            field_name=fname,
                            field_path=fpath,
                            literal_value=raw_val,
                            encoded_variants=self._build_encoded_variants(raw_val),
                            replacement=fn_expr,
                            is_client_function=True,
                            reason=fn_corr.reason,
                        )
                    )
                    working_req = _replace_value_in_request(
                        working_req, raw_val, fn_expr, location_hint=loc
                    )
                    continue

            # 3. User-input parameterization (username, password, search query, email, etc.)
            if (
                self.config.realtime.auto_parameterize
                and not (val_s.isdigit() and len(val_s) <= 3)
                and loc in {
                    ValueLocation.QUERY,
                    ValueLocation.BODY_JSON,
                    ValueLocation.BODY_FORM,
                    ValueLocation.BODY_RAW,
                }
                and not fpath.startswith("cookie.")
                and is_likely_user_input_field(fname)
                and not is_machine_time_or_uuid(val_s, fname)
            ):
                base_param = to_param_var_name(fname)
                p_key = (base_param, raw_val)
                param = self._parameters_by_key.get(p_key)
                if param is None:
                    field_name = _allocate_var_name(base_param, self._used_param_names)
                    param = Parameter(
                        id=f"rt_param_{len(self._parameters_ordered)}",
                        field=field_name,
                        run1_value=raw_val,
                        run2_value=raw_val,
                        used_in_requests=[req_idx],
                        reason=(
                            f"Real-time user-input parameter '{fname}' "
                            f"on [{req_idx}] {req.method} {req.path}."
                        ),
                    )
                    self._parameters_by_key[p_key] = param
                    self._parameters_ordered.append(param)
                elif req_idx not in param.used_in_requests:
                    param = param.model_copy(
                        update={"used_in_requests": sorted([*param.used_in_requests, req_idx])}
                    )
                    self._parameters_by_key[p_key] = param
                    self._replace_ordered_param(param)

                param_expr = f"${{{param.field}}}"
                replacements.append(
                    ReplacementSpec(
                        correlation_id=param.id,
                        target_sample_id=payload.sample_id,
                        location=loc.value,
                        field_name=fname,
                        field_path=fpath,
                        literal_value=raw_val,
                        encoded_variants=self._build_encoded_variants(raw_val),
                        replacement=param_expr,
                        is_parameter=True,
                        reason=param.reason,
                    )
                )
                working_req = _replace_value_in_request(
                    working_req, raw_val, param_expr, location_hint=loc
                )

        self._kept_requests[req_idx] = working_req
        # Index current response AFTER correlating its outgoing request so it cannot self-correlate
        self._index.index_response(req, payload.sample_id)

        if self._default_host is None and req.host:
            self._default_protocol = (req.protocol or "https").lower()
            self._default_host = req.host
            if req.port is not None:
                self._default_port = req.port
            else:
                self._default_port = 443 if self._default_protocol == "https" else 80

        matches_default = bool(
            self._default_host
            and req.host == self._default_host
            and (req.protocol or "https").lower() == (self._default_protocol or "https")
            and (
                req.port == self._default_port
                or (
                    req.port is None
                    and self._default_port
                    == (443 if (req.protocol or "https").lower() == "https" else 80)
                )
            )
        )
        endpoint_defaults = (
            EndpointDefaultsSpec(
                protocol=self._default_protocol or "",
                host=self._default_host or "",
                port=str(self._default_port) if self._default_port is not None else "",
                matches_default=matches_default,
            )
            if self._default_host
            else None
        )
        sampler_action = derive_action_from_path(working_req.path)
        sampler_path_slug = self._derive_sampler_slug(working_req)
        users_csv_str = render_users_csv(self._parameters_ordered)

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return SampleAnalysisResponse(
            sample_id=payload.sample_id,
            kept=True,
            add_extractors=add_extractors,
            replacements=replacements,
            correlations=new_or_updated_corrs,
            parameters=list(self._parameters_ordered),
            endpoint_defaults=endpoint_defaults,
            sampler_action=sampler_action,
            sampler_path_slug=sampler_path_slug,
            users_csv=users_csv_str,
            warnings=warnings,
            latency_ms=round(elapsed_ms, 3),
        )

    def _replace_ordered_corr(self, updated: Correlation) -> None:
        for i, item in enumerate(self._correlations_ordered):
            if item.id == updated.id:
                self._correlations_ordered[i] = updated
                return

    def export_reports(self, out_dir: str) -> dict[str, str]:
        """Write offline HTML/CSV correlation summary reports for the live session."""
        from pathlib import Path

        from correlateiq.report import generate_report_csv, generate_report_html

        target = Path(out_dir)
        target.mkdir(parents=True, exist_ok=True)
        html_str = generate_report_html(
            correlations=self._correlations_ordered,
            parameters=self._parameters_ordered,
            filtered_run1=self._filtered_requests,
            alignment=None,
            config=self.config,
        )
        csv_str = generate_report_csv(
            self._correlations_ordered, self._parameters_ordered, self.config
        )
        html_path = target / "realtime_report.html"
        csv_path = target / "realtime_report.csv"
        html_path.write_text(html_str, encoding="utf-8")
        csv_path.write_text(csv_str, encoding="utf-8")
        paths: dict[str, str] = {"report_html": str(html_path), "report_csv": str(csv_path)}
        if self._parameters_ordered:
            users_path = target / "users.csv"
            users_path.write_text(render_users_csv(self._parameters_ordered), encoding="utf-8")
            paths["users_csv"] = str(users_path)
        return paths


def run_ndjson_worker(
    *,
    config: CorrelateConfig | None = None,
    stdin: Any = None,
    stdout: Any = None,
) -> None:
    """Run persistent NDJSON IPC worker over stdin/stdout for JMeter live integration."""
    import sys

    in_stream = stdin if stdin is not None else sys.stdin
    out_stream = stdout if stdout is not None else sys.stdout
    base_cfg = config or CorrelateConfig.load()
    session = RealTimeSession(base_cfg)

    def _emit(obj: dict[str, Any]) -> None:
        out_stream.write(json.dumps(obj, ensure_ascii=False) + "\n")
        out_stream.flush()

    _emit({"type": "ready", "version": "0.1.0"})

    for raw_line in in_stream:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
            cmd = str(msg.get("type", "")).lower()
            if cmd == "ping":
                _emit({"type": "pong"})
            elif cmd == "start_session":
                overrides = msg.get("config_overrides")
                sess_cfg = (
                    CorrelateConfig.load(overrides=overrides)
                    if isinstance(overrides, dict) and overrides
                    else base_cfg
                )
                session = RealTimeSession(sess_cfg)
                _emit({"type": "session_started"})
            elif cmd == "process_sample":
                payload = LiveSamplePayload.model_validate(msg.get("sample", msg))
                res = session.process_sample(payload)
                _emit(res.model_dump(mode="json"))
            elif cmd == "export_reports":
                out_dir = str(msg.get("out_dir", "./out"))
                paths = session.export_reports(out_dir)
                _emit({"type": "reports_exported", "paths": paths})
            elif cmd == "stop_session":
                _emit(
                    {
                        "type": "session_stopped",
                        "kept_count": len(session.kept_requests),
                        "filtered_count": len(session.filtered_requests),
                        "correlation_count": len(session.correlations),
                        "parameter_count": len(session.parameters),
                    }
                )
            elif cmd == "shutdown":
                _emit({"type": "bye"})
                break
            else:
                _emit({"type": "error", "message": f"Unknown command: {cmd}"})
        except Exception as exc:
            _emit({"type": "error", "message": str(exc)})
