"""Step 4: Field-level diffing and initial classification across aligned pairs."""

from __future__ import annotations

import json
import math
import re
from difflib import SequenceMatcher
from typing import Any

from lxml import etree

from correlateiq.config import CorrelationSettings, DiffConfig
from correlateiq.model import (
    AlignmentPair,
    BodyType,
    Diff,
    DiffClassification,
    Request,
    UserInputRow,
    ValueLocation,
)

_EPOCH_10_RE = re.compile(r"^1[4-9]\d{8}$")
_EPOCH_13_RE = re.compile(r"^1[4-9]\d{11}$")
_ISO_DATE_MS_RE = re.compile(
    r"^(20\d{2}-\d{2}-\d{2})([T ])(\d{2}:\d{2}:\d{2})\.(\d{3})(Z|[+-]\d{2}:?\d{2})?$"
)
_ISO_DATE_RE = re.compile(
    r"^(20\d{2}-\d{2}-\d{2})([T ])(\d{2}:\d{2}:\d{2})(Z|[+-]\d{2}:?\d{2})?$"
)
_COMPACT_DATETIME_RE = re.compile(
    r"^(20\d{2})(0[1-9]|1[0-2])([0-2]\d|3[01])([01]\d|2[0-3])[0-5]\d[0-5]\d$"
)
_COMPACT_DATETIME_MS_RE = re.compile(
    r"^(20\d{2})(0[1-9]|1[0-2])([0-2]\d|3[01])([01]\d|2[0-3])[0-5]\d[0-5]\d\d{3}$"
)
_DATE_YMD_DASH_RE = re.compile(r"^(20\d{2})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")
_DATE_YMD_SLASH_RE = re.compile(r"^(20\d{2})/(0[1-9]|1[0-2])/(0[1-9]|[12]\d|3[01])$")
_DATE_COMPACT_RE = re.compile(r"^(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])$")
_DATE_DMY_DASH_RE = re.compile(r"^(0[1-9]|[12]\d|3[01])-(0[1-9]|1[0-2])-(20\d{2})$")
_DATE_DMY_SLASH_RE = re.compile(r"^(0[1-9]|[12]\d|3[01])/(0[1-9]|1[0-2])/(20\d{2})$")
_EMBEDDED_EPOCH_13_RE = re.compile(r"(?<!\d)(1[4-9]\d{11})(?!\d)")
_EMBEDDED_EPOCH_10_RE = re.compile(r"(?<!\d)(1[4-9]\d{8})(?!\d)")
_EMBEDDED_DATE_DASH_RE = re.compile(
    r"(?<!\d)(20\d{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01]))(?!\d)"
)
_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE
)
_JWT_RE = re.compile(r"^eyJ[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}$")
_HEX_TOKEN_RE = re.compile(r"^(?=.*\d)(?=.*[a-fA-F])[0-9a-fA-F]{6,}$")
_RANDOM_HEX_RE = re.compile(r"^[0-9a-f]{12,}$", re.IGNORECASE)
_RANDOM_ALNUM_RE = re.compile(r"^(?=.*[a-zA-Z])(?=.*\d)[A-Za-z0-9_-]{12,}$")
_MIXED_TOKEN_RE = re.compile(r"^(?=.*[A-Za-z])(?=.*\d)[A-Za-z0-9._~+/=-]{4,}$")
_AUTH_SCHEME_RE = re.compile(
    r"^(Bearer|Token|JWT|ApiKey|Api-Key|OAuth|HMAC|Digest)\s+(\S+)$", re.IGNORECASE
)
_BIRTH_FIELD_RE = re.compile(r"(?:dob|birth)", re.IGNORECASE)

_VOLATILE_DEFAULT_HEADERS = frozenset(
    {
        "user-agent",
        "accept",
        "accept-encoding",
        "accept-language",
        "if-none-match",
        "if-modified-since",
        "cache-control",
        "pragma",
    }
)
_STATIC_BOILERPLATE_HEADERS = _VOLATILE_DEFAULT_HEADERS | frozenset(
    {
        "content-type",
        "origin",
        "referer",
        "x-requested-with",
        "upgrade-insecure-requests",
        "dnt",
        "te",
        "priority",
    }
)
_STATIC_BOILERPLATE_VALUES = frozenset(
    {
        "application/json",
        "application/x-www-form-urlencoded",
        "multipart/form-data",
        "text/html",
        "text/plain",
        "application/xml",
        "utf-8",
        "en-us",
        "en_us",
        "keep-alive",
        "gzip",
        "deflate",
        "br",
        "zstd",
        "http",
        "https",
        "localhost",
        "127.0.0.1",
        "mozilla/5.0",
        "xmlhttprequest",
        "same-origin",
        "same-site",
        "cross-site",
        "cors",
        "navigate",
        "no-cache",
        "no-store",
    }
)
_CLOCK_HHMM_RE = re.compile(r"^\d{2}:\d{2}(?::\d{2})?$")

_USER_INPUT_FIELD_NAMES = frozenset(
    {
        "username",
        "user",
        "user_name",
        "login",
        "email",
        "e_mail",
        "mail",
        "password",
        "passwd",
        "pwd",
        "pass",
        "pin",
        "search",
        "query",
        "keyword",
        "firstname",
        "lastname",
        "fullname",
        "fname",
        "lname",
        "phone",
        "mobile",
        "address",
        "city",
        "state",
        "zip",
        "zipcode",
        "pincode",
        "country",
    }
)


def is_likely_user_input_field(field_name: str) -> bool:
    """Return True if `field_name` matches a common user-input/credential parameter name."""
    norm = re.sub(r"[^a-z0-9_]", "", field_name.strip().lower())
    if not norm:
        return False
    if norm in _USER_INPUT_FIELD_NAMES:
        return True
    parts = [p for p in re.split(r"[^a-z0-9]+", field_name.strip().lower()) if p]
    return bool(parts and parts[-1] in _USER_INPUT_FIELD_NAMES)


def flatten_json(data: Any, prefix: str = "$") -> list[tuple[str, str, str]]:
    """Flatten nested JSON objects/arrays into `(json_path, field_name, str_value)` tuples."""
    results: list[tuple[str, str, str]] = []
    if isinstance(data, dict):
        for key, val in data.items():
            child_path = f"{prefix}.{key}"
            if isinstance(val, (dict, list)):
                results.extend(flatten_json(val, child_path))
            elif val is not None:
                results.append((child_path, str(key), _json_scalar_str(val)))
    elif isinstance(data, list):
        for idx, item in enumerate(data):
            child_path = f"{prefix}[{idx}]"
            if isinstance(item, (dict, list)):
                results.extend(flatten_json(item, child_path))
            elif item is not None:
                results.append((child_path, f"[{idx}]", _json_scalar_str(item)))
    elif data is not None:
        results.append((prefix, prefix.rsplit(".", 1)[-1], _json_scalar_str(data)))
    return results


def _json_scalar_str(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    return str(val)


_AUTH_UNWRAP_RE = re.compile(
    r"^(Bearer|Token|JWT|ApiKey|Api-Key|OAuth|HMAC)\s+(\S+)$", re.IGNORECASE
)


def _shannon_entropy(text: str) -> float:
    if not text:
        return 0.0
    freq: dict[str, int] = {}
    for ch in text:
        freq[ch] = freq.get(ch, 0) + 1
    n = len(text)
    return -sum((c / n) * math.log2(c / n) for c in freq.values())


def is_date_value(val: str) -> tuple[str, str] | None:
    """Detect common daily/calendar date formats and return matching JMeter `__time` expression."""
    m_ms = _ISO_DATE_MS_RE.match(val)
    if m_ms:
        sep = "'T'" if m_ms.group(2) == "T" else " "
        tz = "'Z'" if m_ms.group(5) == "Z" else ""
        return f"${{__time(yyyy-MM-dd{sep}HH:mm:ss.SSS{tz},)}}", "ISO-8601 ms timestamp detected"
    m_iso = _ISO_DATE_RE.match(val)
    if m_iso:
        sep = "'T'" if m_iso.group(2) == "T" else " "
        tz = "'Z'" if m_iso.group(4) == "Z" else ""
        return f"${{__time(yyyy-MM-dd{sep}HH:mm:ss{tz},)}}", "ISO-8601 timestamp detected"
    if _COMPACT_DATETIME_MS_RE.match(val):
        return "${__time(yyyyMMddHHmmssSSS,)}", "Compact datetime (ms) timestamp detected"
    if _COMPACT_DATETIME_RE.match(val):
        return "${__time(yyyyMMddHHmmss,)}", "Compact datetime timestamp detected"
    if _DATE_YMD_DASH_RE.match(val):
        return "${__time(yyyy-MM-dd,)}", "Daily date (YYYY-MM-DD) detected"
    if _DATE_YMD_SLASH_RE.match(val):
        return "${__time(yyyy/MM/dd,)}", "Daily date (YYYY/MM/DD) detected"
    if _DATE_COMPACT_RE.match(val):
        return "${__time(yyyyMMdd,)}", "Daily compact date (YYYYMMDD) detected"
    if _DATE_DMY_DASH_RE.match(val):
        return "${__time(dd-MM-yyyy,)}", "Daily date (DD-MM-YYYY) detected"
    if _DATE_DMY_SLASH_RE.match(val):
        return "${__time(dd/MM/yyyy,)}", "Daily date (DD/MM/YYYY) detected"
    return None


def is_machine_time_or_uuid(val: str, field_name: str = "") -> bool:
    """Return True for unambiguous epochs, timestamps, dates (non-DOB), or UUIDs."""
    if _EPOCH_10_RE.match(val) or _EPOCH_13_RE.match(val) or _UUID_RE.match(val):
        return True
    if not _BIRTH_FIELD_RE.search(field_name) and is_date_value(val) is not None:
        return True
    return bool(
        _EMBEDDED_EPOCH_13_RE.search(val)
        or _EMBEDDED_EPOCH_10_RE.search(val)
        or (not _BIRTH_FIELD_RE.search(field_name) and _EMBEDDED_DATE_DASH_RE.search(val))
    )


def is_dynamic_field_name(field_name: str, patterns: list[str] | None = None) -> bool:
    """Return True if `field_name` suggests a dynamic token, session, key, or ID."""
    if not field_name or is_likely_user_input_field(field_name):
        return False
    lower = field_name.strip().lower()
    pats = patterns or CorrelationSettings().dynamic_field_patterns
    if any(p.lower() in lower for p in pats):
        return True
    norm = re.sub(r"[^a-z0-9]+", "_", lower).strip("_")
    parts = [p for p in norm.split("_") if p]
    if parts and parts[-1] in {
        "id",
        "code",
        "key",
        "token",
        "hash",
        "sig",
        "nonce",
        "ver",
        "no",
        "num",
        "number",
        "ref",
        "reference",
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
        "uuid",
        "guid",
        "handle",
        "cursor",
        "state",
        "secret",
        "otp",
        "ticket",
        "slug",
        "checksum",
        "digest",
        "session",
        "salt",
        "auth",
    }:
        return True
    return bool(
        re.search(
            r"[a-z0-9](?:Id|Key|Token|Hash|Sig|Nonce|Code|No|Num|Number|Ref|Reference|Uid|Sid|Cid|Uuid|Guid|Handle|Cursor|State|Ticket|Session|Secret)$",
            field_name,
        )
    )


def has_dynamic_value_shape(
    val: str,
    location: ValueLocation | None = None,
    field_name: str = "",
) -> bool:
    """Return True if `val` has machine-generated, token, ID, or date characteristics."""
    if not val:
        return False
    if _UUID_RE.match(val) or _JWT_RE.match(val):
        return True
    if _EPOCH_10_RE.match(val) or _EPOCH_13_RE.match(val) or _CLOCK_HHMM_RE.match(val):
        return True
    if is_date_value(val) is not None or is_machine_time_or_uuid(val, field_name):
        return True
    if _HEX_TOKEN_RE.match(val) or _RANDOM_HEX_RE.match(val):
        return True
    if _MIXED_TOKEN_RE.match(val):
        return True
    if val.isdigit():
        if location == ValueLocation.PATH and len(val) >= 3:
            return True
        if len(val) >= 5:
            return True
        return len(val) >= 4 and is_dynamic_field_name(field_name)
    return len(val) >= 8 and _shannon_entropy(val) >= 3.25 and (
        (not val.islower() and not val.isupper())
        or (val.isalnum() and len(val) >= 12)
    )


def _unwrap_auth_header(header_name: str, val1: str, val2: str) -> tuple[str, str, str, str]:
    """Unwrap auth schemes like `Bearer <tok>` so source matching works on the token itself."""
    m1 = _AUTH_UNWRAP_RE.match(val1.strip())
    m2 = _AUTH_UNWRAP_RE.match(val2.strip())
    if m1 and m2 and m1.group(1).lower() == m2.group(1).lower():
        fname = f"{header_name}_token" if header_name.lower() == "authorization" else header_name
        return fname, f"header.{header_name}.token", m1.group(2), m2.group(2)
    return header_name, f"header.{header_name}", val1, val2


def suggest_client_function(
    val1: str,
    val2: str,
    *,
    allow_same_value_dates: bool = False,
    field_name: str = "",
) -> tuple[str, str] | None:
    """Detect client-generated timestamps, dates, UUIDs, or random strings."""
    if _EPOCH_13_RE.match(val1) and _EPOCH_13_RE.match(val2):
        return "${__time(,)}", "13-digit epoch millisecond timestamp detected"
    if _EPOCH_10_RE.match(val1) and _EPOCH_10_RE.match(val2):
        return "${__time(/1000,)}", "10-digit epoch second timestamp detected"
    if not _BIRTH_FIELD_RE.search(field_name):
        date_hint1 = is_date_value(val1)
        date_hint2 = is_date_value(val2)
        if date_hint1 is not None and date_hint2 is not None and date_hint1[0] == date_hint2[0]:
            return date_hint1
    if _CLOCK_HHMM_RE.match(val1) and _CLOCK_HHMM_RE.match(val2):
        fmt = "HH:mm:ss" if len(val1) == 8 else "HH:mm"
        return f"${{__time({fmt},)}}", "Clock time value detected"
    if _UUID_RE.match(val1) and _UUID_RE.match(val2):
        return "${__UUID()}", "UUID v4/client identifier detected"
    for emb_re, fn_expr, desc in (
        (_EMBEDDED_EPOCH_13_RE, "${__time(,)}", "Embedded 13-digit epoch ms timestamp detected"),
        (
            _EMBEDDED_EPOCH_10_RE,
            "${__time(/1000,)}",
            "Embedded 10-digit epoch sec timestamp detected",
        ),
        (
            _EMBEDDED_DATE_DASH_RE,
            "${__time(yyyy-MM-dd,)}",
            "Embedded daily date (YYYY-MM-DD) detected",
        ),
    ):
        if emb_re is _EMBEDDED_DATE_DASH_RE and _BIRTH_FIELD_RE.search(field_name):
            continue
        m1 = emb_re.search(val1)
        m2 = emb_re.search(val2)
        if m1 and m2:
            pre1, suf1 = val1[: m1.start()], val1[m1.end() :]
            pre2, suf2 = val2[: m2.start()], val2[m2.end() :]
            if pre1 == pre2 and suf1 == suf2 and (pre1 or suf1):
                return f"{pre1}{fn_expr}{suf1}", desc
    if not allow_same_value_dates and (
        (_RANDOM_HEX_RE.match(val1) and _RANDOM_HEX_RE.match(val2))
        or (_RANDOM_ALNUM_RE.match(val1) and _RANDOM_ALNUM_RE.match(val2))
    ):
        length = len(val1)
        return (
            f"${{__RandomString({length},abcdefghijklmnopqrstuvwxyz0123456789,)}}",
            "Client-side random alphanumeric/hex token without server source",
        )
    return None


def _match_user_input(
    val1: str,
    val2: str,
    req1: Request,
    user_inputs: list[UserInputRow],
) -> UserInputRow | None:
    for row in user_inputs:
        if row.run1_value == val1 and row.run2_value == val2:
            if row.where_used:
                needle = row.where_used.lower().strip()
                haystack = f"{req1.method} {req1.path} {req1.label}".lower()
                if needle in haystack or req1.path.lower() in needle:
                    return row
            else:
                return row
    # Second pass ignoring where_used if exact values match
    for row in user_inputs:
        if row.run1_value == val1 and row.run2_value == val2:
            return row
    return None


def _pair_kv_lists(
    items1: list[tuple[str, str]],
    items2: list[tuple[str, str]],
    *,
    match_equal: bool = False,
) -> list[tuple[str, str, str, str]]:
    """Pair key-value tuples by key + occurrence index -> (field_name, field_path, v1, v2)."""
    counts1: dict[str, int] = {}
    map1: dict[tuple[str, int], str] = {}
    order: list[tuple[str, int]] = []
    for k, v in items1:
        occ = counts1.get(k, 0)
        counts1[k] = occ + 1
        key = (k, occ)
        map1[key] = v
        order.append(key)

    counts2: dict[str, int] = {}
    map2: dict[tuple[str, int], str] = {}
    for k, v in items2:
        occ = counts2.get(k, 0)
        counts2[k] = occ + 1
        map2[(k, occ)] = v

    out: list[tuple[str, str, str, str]] = []
    for key in order:
        if key in map2:
            v1, v2 = map1[key], map2[key]
            if (v1 == v2) if match_equal else (v1 != v2):
                k, occ = key
                fpath = k if occ == 0 else f"{k}[{occ}]"
                out.append((k, fpath, v1, v2))
    return out


def _flatten_xml_body(raw_xml: str) -> list[tuple[str, str, str]]:
    """Flatten XML body element text and attributes into `(xpath_like, field_name, value)`."""
    try:
        root = etree.fromstring(raw_xml.encode("utf-8"))
    except etree.XMLSyntaxError:
        return []
    out: list[tuple[str, str, str]] = []

    def _walk(el: Any, path: str) -> None:
        tag = str(el.tag).rsplit("}", 1)[-1]
        cur_path = f"{path}/{tag}" if path else f"/{tag}"
        for k, v in el.attrib.items():
            attr_name = str(k).rsplit("}", 1)[-1]
            out.append((f"{cur_path}/@{attr_name}", attr_name, str(v)))
        if el.text and el.text.strip():
            out.append((cur_path, tag, el.text.strip()))
        counts: dict[str, int] = {}
        for child in el:
            ctag = str(child.tag).rsplit("}", 1)[-1]
            idx = counts.get(ctag, 0)
            counts[ctag] = idx + 1
            _walk(child, f"{cur_path}[{idx}]" if idx > 0 else cur_path)

    _walk(root, "")
    return out


def _extract_raw_token_diffs(body1: str, body2: str) -> list[tuple[str, str, str, str]]:
    """Extract differing tokens inside non-JSON/non-form raw bodies."""
    toks1 = re.split(r"([=&,\s;:\"']+)", body1)
    toks2 = re.split(r"([=&,\s;:\"']+)", body2)
    if len(toks1) <= 1 or len(toks2) <= 1:
        return []
    sm = SequenceMatcher(None, toks1, toks2, autojunk=False)
    out: list[tuple[str, str, str, str]] = []
    idx = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "replace":
            s1 = "".join(toks1[i1:i2]).strip()
            s2 = "".join(toks2[j1:j2]).strip()
            if s1 and s2 and s1 != s2:
                out.append((f"rawToken{idx}", f"raw[{idx}]", s1, s2))
                idx += 1
    return out


def _infer_path_field_name(segments: list[str], idx: int) -> str:
    if idx > 0:
        prev = re.sub(r"[^a-zA-Z0-9]+", "", segments[idx - 1])
        if prev:
            return f"{prev}Id"
    return f"pathParam{idx}"


def extract_pair_diffs(
    pair: AlignmentPair,
    config: DiffConfig | None = None,
    user_inputs: list[UserInputRow] | None = None,
    *,
    apply_short_filter: bool = True,
) -> list[Diff]:
    """Extract and classify differing values for a single aligned request pair."""
    if pair.run1_request is None or pair.run2_request is None:
        return []

    cfg = config or DiffConfig()
    inputs = user_inputs or []
    r1 = pair.run1_request
    r2 = pair.run2_request
    ignore_set = {v.lower() for v in cfg.ignore_values}

    raw_candidates: list[tuple[ValueLocation, str, str, str, str]] = []

    # 1. Path segments
    segs1 = [s for s in r1.path.split("/") if s]
    segs2 = [s for s in r2.path.split("/") if s]
    if len(segs1) == len(segs2):
        for idx, (s1, s2) in enumerate(zip(segs1, segs2, strict=True)):
            if s1 != s2:
                fname = _infer_path_field_name(segs1, idx)
                raw_candidates.append((ValueLocation.PATH, fname, f"path[{idx}]", s1, s2))

    # 2. Query params
    for fname, fpath, v1, v2 in _pair_kv_lists(r1.query_params, r2.query_params):
        raw_candidates.append((ValueLocation.QUERY, fname, f"query.{fpath}", v1, v2))

    # 3. Body fields
    if r1.body_type == BodyType.JSON and r2.body_type == BodyType.JSON:
        try:
            j1 = json.loads(r1.body)
            j2 = json.loads(r2.body)
            flat1 = flatten_json(j1)
            flat2 = {p: v for p, _, v in flatten_json(j2)}
            for jpath, fname, v1 in flat1:
                if jpath in flat2 and flat2[jpath] != v1:
                    raw_candidates.append(
                        (ValueLocation.BODY_JSON, fname, jpath, v1, flat2[jpath])
                    )
        except json.JSONDecodeError:
            if r1.body != r2.body:
                raw_candidates.append(
                    (ValueLocation.BODY_RAW, "body", "body", r1.body, r2.body)
                )
    elif r1.body_type == BodyType.FORM_URLENCODED and r2.body_type == BodyType.FORM_URLENCODED:
        for fname, fpath, v1, v2 in _pair_kv_lists(r1.form_params, r2.form_params):
            raw_candidates.append((ValueLocation.BODY_FORM, fname, f"form.{fpath}", v1, v2))
    elif r1.body_type == BodyType.XML and r2.body_type == BodyType.XML:
        xml1 = _flatten_xml_body(r1.body)
        xml2 = {p: v for p, _, v in _flatten_xml_body(r2.body)}
        if xml1 and xml2:
            for xpath, fname, v1 in xml1:
                if xpath in xml2 and xml2[xpath] != v1:
                    raw_candidates.append((ValueLocation.BODY_RAW, fname, xpath, v1, xml2[xpath]))
        elif r1.body != r2.body:
            raw_candidates.append((ValueLocation.BODY_RAW, "body", "body", r1.body, r2.body))
    elif r1.body != r2.body and (r1.body or r2.body):
        tok_diffs = _extract_raw_token_diffs(r1.body, r2.body)
        if tok_diffs:
            for fname, fpath, v1, v2 in tok_diffs:
                raw_candidates.append((ValueLocation.BODY_RAW, fname, fpath, v1, v2))
        else:
            raw_candidates.append((ValueLocation.BODY_RAW, "body", "body", r1.body, r2.body))

    # 4. Functional headers
    h1_lower = {k.lower(): (k, v) for k, v in r1.request_headers.items()}
    h2_lower = {k.lower(): (k, v) for k, v in r2.request_headers.items()}
    for hk_l, (orig_k, v1) in h1_lower.items():
        if hk_l in _VOLATILE_DEFAULT_HEADERS:
            continue
        if hk_l in h2_lower:
            _, v2 = h2_lower[hk_l]
            if v1 != v2:
                h_fname, h_fpath, hv1, hv2 = _unwrap_auth_header(orig_k, v1, v2)
                raw_candidates.append(
                    (ValueLocation.HEADER, h_fname, h_fpath, hv1, hv2)
                )

    diffs: list[Diff] = []
    for idx, (loc, fname, fpath, v1, v2) in enumerate(raw_candidates):
        diff_id = f"d_{pair.pair_index}_{idx}"

        # Ignore common boolean/flag constants
        if v1.strip().lower() in ignore_set and v2.strip().lower() in ignore_set:
            diffs.append(
                Diff(
                    id=diff_id,
                    pair_index=pair.pair_index,
                    run1_request_index=r1.index,
                    run2_request_index=r2.index,
                    location=loc,
                    field_name=fname,
                    field_path=fpath,
                    run1_value=v1,
                    run2_value=v2,
                    classification=DiffClassification.UNKNOWN,
                    ignored=True,
                    ignore_reason="Value is in ignore_values list",
                    reason="Ignored common constant value.",
                )
            )
            continue

        # Check explicit USER_INPUT match first (even if short like 'alice'/'bob')
        matched_input = _match_user_input(v1, v2, r1, inputs)
        if matched_input is not None:
            diffs.append(
                Diff(
                    id=diff_id,
                    pair_index=pair.pair_index,
                    run1_request_index=r1.index,
                    run2_request_index=r2.index,
                    location=loc,
                    field_name=matched_input.field,
                    field_path=fpath,
                    run1_value=v1,
                    run2_value=v2,
                    classification=DiffClassification.USER_INPUT,
                    reason=f"Matched user input sheet field '{matched_input.field}'.",
                )
            )
            continue

        # Check client-generated patterns (never misclassify user-input credential/form fields
        # unless the value itself is an unambiguous epoch/timestamp/date/UUID)
        is_input_loc = loc in {
            ValueLocation.BODY_JSON,
            ValueLocation.BODY_FORM,
            ValueLocation.QUERY,
        }
        client_hint = (
            None
            if (
                is_input_loc
                and is_likely_user_input_field(fname)
                and not is_machine_time_or_uuid(v1, fname)
            )
            else suggest_client_function(v1, v2, field_name=fname)
        )
        if client_hint is not None:
            fn_expr, fn_reason = client_hint
            diffs.append(
                Diff(
                    id=diff_id,
                    pair_index=pair.pair_index,
                    run1_request_index=r1.index,
                    run2_request_index=r2.index,
                    location=loc,
                    field_name=fname,
                    field_path=fpath,
                    run1_value=v1,
                    run2_value=v2,
                    classification=DiffClassification.CLIENT_GENERATED,
                    suggested_function=fn_expr,
                    reason=fn_reason,
                )
            )
            continue

        # Short value check (when apply_short_filter=True and not yet confirmed by source_finder)
        is_short = max(len(v1), len(v2)) < cfg.min_value_length
        diffs.append(
            Diff(
                id=diff_id,
                pair_index=pair.pair_index,
                run1_request_index=r1.index,
                run2_request_index=r2.index,
                location=loc,
                field_name=fname,
                field_path=fpath,
                run1_value=v1,
                run2_value=v2,
                classification=DiffClassification.UNKNOWN,
                ignored=apply_short_filter and is_short,
                ignore_reason=(
                    f"Length < min_value_length ({cfg.min_value_length}) and unconfirmed"
                    if (apply_short_filter and is_short)
                    else ""
                ),
                reason="Pending server-source lookup or manual review.",
            )
        )

    return diffs


def diff_aligned_pairs(
    pairs: list[AlignmentPair],
    config: DiffConfig | None = None,
    user_inputs: list[UserInputRow] | None = None,
    *,
    apply_short_filter: bool = True,
) -> list[Diff]:
    """Diff all aligned pairs in deterministic order."""
    all_diffs: list[Diff] = []
    for pair in pairs:
        if pair.run1_request is not None and pair.run2_request is not None:
            all_diffs.extend(
                extract_pair_diffs(
                    pair,
                    config=config,
                    user_inputs=user_inputs,
                    apply_short_filter=apply_short_filter,
                )
            )
    return all_diffs


def _iter_request_input_fields(req: Request) -> list[tuple[str, str]]:
    """Extract `(field_name, value)` pairs from JSON body, form body, and query params."""
    fields: list[tuple[str, str]] = []
    for k, v in req.query_params:
        fields.append((k, v))
    if req.body_type == BodyType.FORM_URLENCODED:
        for k, v in req.form_params:
            fields.append((k, v))
    elif req.body_type == BodyType.JSON and req.body:
        try:
            parsed = json.loads(req.body)
        except json.JSONDecodeError:
            parsed = None
        if parsed is not None:
            for _, fname, val in flatten_json(parsed):
                fields.append((fname, val))
    return fields


def collect_static_input_candidates(
    pairs: list[AlignmentPair],
    existing_inputs: list[UserInputRow] | None = None,
    ignore_values: list[str] | None = None,
) -> list[UserInputRow]:
    """Find common user-input fields (e.g. username, password) even when Run 1 & Run 2 used same values."""  # noqa: E501
    existing_keys = {
        (r.field.strip().lower(), r.run1_value) for r in (existing_inputs or [])
    }
    ignore_set = {v.lower() for v in (ignore_values or ["true", "false", "null", "0", "1"])}
    seen: set[tuple[str, str]] = set()
    candidates: list[UserInputRow] = []

    for pair in pairs:
        r1 = pair.run1_request
        r2 = pair.run2_request
        if r1 is None:
            continue
        r2_fields = dict(_iter_request_input_fields(r2)) if r2 is not None else {}
        for fname, val in _iter_request_input_fields(r1):
            if not is_likely_user_input_field(fname):
                continue
            if len(val) < 2 or val.strip().lower() in ignore_set:
                continue
            if "${" in val:
                continue
            val2 = r2_fields.get(fname, val)
            if val2 != val:
                # Differing values are already handled by diff_aligned_pairs
                continue
            key = (fname.strip().lower(), val)
            if key in existing_keys or key in seen:
                continue
            seen.add(key)
            candidates.append(
                UserInputRow(
                    field=fname,
                    run1_value=val,
                    run2_value=val,
                    where_used=f"{r1.method} {r1.path}",
                )
            )
    return candidates


_MULTIPART_FIELD_RE = re.compile(
    r'Content-Disposition:\s*form-data;\s*name="([^"]+)"(?![^\r\n]*filename=)'
    r'[^\r\n]*\r?\n(?:[^\r\n]+\r?\n)*?\r?\n(.*?)(?=\r?\n--|$)',
    re.IGNORECASE | re.DOTALL,
)
_RAW_KV_RE = re.compile(r'["\']?([A-Za-z0-9_.-]+)["\']?\s*[:=]\s*["\']?([^"\'&\s;\r\n,}{]+)["\']?')


def _extract_raw_kv_fields(req: Request) -> list[tuple[str, str, str]]:
    """Extract `(field_name, field_path, value)` tuples from multipart or raw text bodies."""
    if not req.body:
        return []
    out: list[tuple[str, str, str]] = []
    if req.body_type == BodyType.MULTIPART:
        for idx, m in enumerate(_MULTIPART_FIELD_RE.finditer(req.body)):
            val = m.group(2).strip()
            if val and len(val) <= 2048:
                out.append((m.group(1), f"multipart.{m.group(1)}[{idx}]", val))
        return out
    for idx, m in enumerate(_RAW_KV_RE.finditer(req.body)):
        val = m.group(2).strip()
        if val and len(val) <= 2048:
            out.append((m.group(1), f"raw.{m.group(1)}[{idx}]", val))
    if not out:
        stripped = req.body.strip()
        if stripped and len(stripped) <= 256 and is_machine_time_or_uuid(stripped):
            out.append(("body", "body", stripped))
    return out


def _iter_same_value_fields(r1: Request, r2: Request) -> list[tuple[ValueLocation, str, str, str]]:
    """Collect `(location, field_name, field_path, value)` identical across `r1` and `r2`."""
    candidates: list[tuple[ValueLocation, str, str, str]] = []

    # 1. Path segments (skip short/plain lowercase route nouns)
    segs1 = [s for s in r1.path.split("/") if s]
    segs2 = [s for s in r2.path.split("/") if s]
    if len(segs1) == len(segs2):
        for idx, (s1, s2) in enumerate(zip(segs1, segs2, strict=True)):
            if s1 == s2 and not (s1.isalpha() and s1.islower() and len(s1) < 12):
                fname = _infer_path_field_name(segs1, idx)
                candidates.append((ValueLocation.PATH, fname, f"path[{idx}]", s1))

    # 2. Query params
    for fname, fpath, v1, _ in _pair_kv_lists(r1.query_params, r2.query_params, match_equal=True):
        candidates.append((ValueLocation.QUERY, fname, f"query.{fpath}", v1))

    # 3. Body fields
    if r1.body_type == BodyType.JSON and r2.body_type == BodyType.JSON:
        try:
            j1 = json.loads(r1.body)
            j2 = json.loads(r2.body)
            flat1 = flatten_json(j1)
            flat2 = {p: v for p, _, v in flatten_json(j2)}
            for jpath, fname, v1 in flat1:
                if jpath in flat2 and flat2[jpath] == v1:
                    candidates.append((ValueLocation.BODY_JSON, fname, jpath, v1))
        except json.JSONDecodeError:
            pass
    elif r1.body_type == BodyType.FORM_URLENCODED and r2.body_type == BodyType.FORM_URLENCODED:
        for fname, fpath, v1, _ in _pair_kv_lists(r1.form_params, r2.form_params, match_equal=True):
            candidates.append((ValueLocation.BODY_FORM, fname, f"form.{fpath}", v1))
    elif r1.body_type == BodyType.XML and r2.body_type == BodyType.XML:
        xml1 = _flatten_xml_body(r1.body)
        xml2 = {p: v for p, _, v in _flatten_xml_body(r2.body)}
        for xpath, fname, v1 in xml1:
            if xpath in xml2 and xml2[xpath] == v1:
                candidates.append((ValueLocation.BODY_RAW, fname, xpath, v1))
    elif r1.body and r1.body == r2.body:
        for fname, fpath, v1 in _extract_raw_kv_fields(r1):
            candidates.append((ValueLocation.BODY_RAW, fname, fpath, v1))

    # 4. Functional headers (including unwrapped Bearer / Token auth headers)
    h1_lower = {k.lower(): (k, v) for k, v in r1.request_headers.items()}
    h2_lower = {k.lower(): (k, v) for k, v in r2.request_headers.items()}
    for hk_l, (orig_k, v1) in h1_lower.items():
        if hk_l in _STATIC_BOILERPLATE_HEADERS or hk_l.startswith(("sec-fetch-", "sec-ch-ua")):
            continue
        if hk_l in h2_lower and h2_lower[hk_l][1] == v1:
            h_fname, h_fpath, hv1, _ = _unwrap_auth_header(orig_k, v1, v1)
            candidates.append((ValueLocation.HEADER, h_fname, h_fpath, hv1))

    return candidates


def collect_same_value_candidates(
    pairs: list[AlignmentPair],
    diff_config: DiffConfig | None = None,
    corr_settings: CorrelationSettings | None = None,
    user_inputs: list[UserInputRow] | None = None,
    *,
    detect_dates: bool = True,
) -> list[Diff]:
    """Collect unchanged (`run1 == run2`) request values that could be daily/server-sourced tokens.

    Catches tokens, CSRF values, JWTs, headers, IDs, and daily dates even when both runs were
    recorded on the same day or with identical payloads.
    """
    cfg = diff_config or DiffConfig()
    c_cfg = corr_settings or CorrelationSettings()
    inputs = user_inputs or []
    ignore_set = {v.lower() for v in cfg.ignore_values}
    patterns = c_cfg.dynamic_field_patterns
    out: list[Diff] = []

    for pair in pairs:
        r1 = pair.run1_request
        r2 = pair.run2_request
        if r1 is None or r2 is None:
            continue

        seen_pair_keys: set[tuple[ValueLocation, str, str]] = set()
        for idx, (loc, fname, fpath, val) in enumerate(_iter_same_value_fields(r1, r2)):
            val_s = val.strip()
            if not val_s or "${" in val_s:
                continue
            val_l = val_s.lower()
            if val_l in ignore_set or val_l in _STATIC_BOILERPLATE_VALUES:
                continue
            if _match_user_input(val, val, r1, inputs) is not None:
                continue
            is_input_loc = loc in {
                ValueLocation.QUERY,
                ValueLocation.BODY_JSON,
                ValueLocation.BODY_FORM,
                ValueLocation.BODY_RAW,
            }
            if is_input_loc and is_likely_user_input_field(fname) and not is_machine_time_or_uuid(val_s, fname):  # noqa: E501
                continue

            is_dyn_name = is_dynamic_field_name(fname, patterns)
            use_short_min = is_dyn_name or (loc == ValueLocation.PATH and val_s.isdigit())
            min_len = 3 if use_short_min else cfg.min_value_length
            if len(val_s) < min_len:
                continue

            dedup_key = (loc, fpath, val)
            if dedup_key in seen_pair_keys:
                continue
            seen_pair_keys.add(dedup_key)

            diff_id = f"s_{pair.pair_index}_{idx}"
            if detect_dates:
                client_hint = suggest_client_function(
                    val, val, allow_same_value_dates=True, field_name=fname
                )
                if client_hint is not None:
                    fn_expr, fn_reason = client_hint
                    out.append(
                        Diff(
                            id=diff_id,
                            pair_index=pair.pair_index,
                            run1_request_index=r1.index,
                            run2_request_index=r2.index,
                            location=loc,
                            field_name=fname,
                            field_path=fpath,
                            run1_value=val,
                            run2_value=val,
                            classification=DiffClassification.CLIENT_GENERATED,
                            suggested_function=fn_expr,
                            reason=f"{fn_reason} (same value in both runs).",
                        )
                    )
                    continue

            out.append(
                Diff(
                    id=diff_id,
                    pair_index=pair.pair_index,
                    run1_request_index=r1.index,
                    run2_request_index=r2.index,
                    location=loc,
                    field_name=fname,
                    field_path=fpath,
                    run1_value=val,
                    run2_value=val,
                    classification=DiffClassification.UNKNOWN,
                    reason="Same value across runs; checking earlier server responses.",
                )
            )

    return out
