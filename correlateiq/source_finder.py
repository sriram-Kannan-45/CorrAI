"""Step 5: Locate server-generated dynamic values in earlier responses across both runs."""

from __future__ import annotations

import base64
import html
import json
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, quote, quote_plus, urlsplit

from lxml import html as lxml_html

from correlateiq.config import CorrelationSettings, DiffConfig
from correlateiq.diff import (
    _flatten_xml_body,
    flatten_json,
    has_dynamic_value_shape,
    is_date_value,
    is_dynamic_field_name,
)
from correlateiq.model import (
    AlignmentPair,
    Diff,
    DiffClassification,
    Request,
    ValueLocation,
)

_BOILERPLATE_RESPONSE_HEADERS = frozenset(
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


@dataclass(frozen=True)
class SourceCandidate:
    """Confirmed or candidate server response source for a differing or same-value token."""

    diff: Diff
    source_request_index: int
    source_pair_index: int
    source_request_label: str
    structure: str  # json | html_input | html_attr | xml | header | script_kv | text
    scope_target: str  # body | headers
    encoding: str  # raw | url | html | base64
    encoded_val1: str
    encoded_val2: str
    json_path: str = ""
    header_name: str = ""
    attr_name: str = ""
    input_name: str = ""
    context_snippet: str = ""
    confidence: float = 0.0
    confirmed_both_runs: bool = False
    is_same_value: bool = False
    high_signal_static: bool = True


def _encode_variants(val: str, allowed: list[str]) -> list[tuple[str, str]]:
    """Return unique `(encoding_name, encoded_value)` pairs for searching responses."""
    variants: list[tuple[str, str]] = []
    seen: set[str] = set()

    def _add(enc: str, v: str) -> None:
        if v and v not in seen:
            seen.add(v)
            variants.append((enc, v))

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


def _parse_json_safe(text: str) -> Any | None:
    stripped = text.lstrip()
    if not stripped.startswith(("{", "[")):
        return None
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        return None


def _eval_simple_jsonpath(data: Any, json_path: str) -> str | None:
    """Evaluate a deterministic `$...` JSONPath expression created by `flatten_json`."""
    if not json_path.startswith("$"):
        return None
    rest = json_path[1:]
    cur: Any = data
    token_re = re.compile(r"\.([^.\[]+)|\[(\d+)\]")
    pos = 0
    while pos < len(rest):
        m = token_re.match(rest, pos)
        if not m:
            return None
        key, idx = m.group(1), m.group(2)
        if key is not None:
            if not isinstance(cur, dict) or key not in cur:
                return None
            cur = cur[key]
        elif idx is not None:
            i = int(idx)
            if not isinstance(cur, list) or i >= len(cur):
                return None
            cur = cur[i]
        pos = m.end()
    if cur is None or isinstance(cur, (dict, list)):
        return None
    if isinstance(cur, bool):
        return "true" if cur else "false"
    return str(cur)


def _snippet_around(text: str, needle: str, radius: int = 45) -> str:
    idx = text.find(needle)
    if idx < 0:
        return ""
    start = max(0, idx - radius)
    end = min(len(text), idx + len(needle) + radius)
    return text[start:end].replace("\r", " ").replace("\n", " ")


def _search_html_response(
    resp1: str,
    resp2: str,
    v1: str,
    v2: str,
) -> tuple[str, str, str, str] | None:
    """Find `v1` in HTML elements/attributes and confirm `v2` at the same element in `resp2`.

    Returns `(structure, input_name, attr_name, snippet)` or None.
    """
    if "<" not in resp1:
        return None
    try:
        doc1 = lxml_html.fromstring(resp1)
        doc2 = lxml_html.fromstring(resp2)
    except Exception:
        return None

    # 1. Prefer <input name="..." value="...">
    for el1 in doc1.xpath(".//input[@value]"):
        if el1.get("value") == v1:
            name = el1.get("name") or el1.get("id") or ""
            if name:
                matches2 = doc2.xpath(
                    f".//input[@name={_xpath_literal(name)} or @id={_xpath_literal(name)}]"
                )
                for el2 in matches2:
                    if el2.get("value") == v2:
                        return ("html_input", name, "value", _snippet_around(resp1, v1))

    # 2. General HTML attribute match on same tag + identifying attribute
    for el1 in doc1.iter():
        tag = str(el1.tag)
        for attr, aval in el1.attrib.items():
            if aval == v1:
                key_attr = "name" if "name" in el1.attrib else ("id" if "id" in el1.attrib else "")
                if key_attr:
                    kval = el1.attrib[key_attr]
                    for el2 in doc2.xpath(f".//{tag}[@{key_attr}={_xpath_literal(kval)}]"):
                        if el2.get(attr) == v2:
                            return ("html_attr", kval, attr, _snippet_around(resp1, v1))
                elif attr.startswith("data-") or attr not in {
                    "class",
                    "style",
                    "href",
                    "src",
                    "value",
                    "type",
                }:
                    for el2 in doc2.xpath(f".//{tag}[@{attr}]"):
                        if el2.get(attr) == v2:
                            return ("html_attr", attr, attr, _snippet_around(resp1, v1))
            elif attr in {"href", "action", "src", "content"} and v1 in aval and "?" in aval:
                q1 = parse_qsl(urlsplit(aval).query, keep_blank_values=True)
                for qk, qv in q1:
                    if qv == v1:
                        for el2 in doc2.xpath(f".//{tag}[@{attr}]"):
                            aval2 = el2.get(attr) or ""
                            if "?" in aval2:
                                q2 = dict(parse_qsl(urlsplit(aval2).query, keep_blank_values=True))
                                if q2.get(qk) == v2:
                                    return ("html_attr", qk, attr, _snippet_around(resp1, v1))
    return None


def _search_xml_response(
    resp1: str,
    resp2: str,
    v1: str,
    v2: str,
) -> tuple[str, str, str] | None:
    """Find `v1` in XML element text or attributes and confirm `v2` at the same XPath in `resp2`."""
    stripped = resp1.lstrip()
    if not stripped.startswith("<") or "<html" in stripped[:400].lower() or "<!doctype html" in stripped[:400].lower():  # noqa: E501
        return None
    flat1 = _flatten_xml_body(resp1)
    flat2 = {p: val for p, _, val in _flatten_xml_body(resp2)}
    if not flat1 or not flat2:
        return None
    for xpath, fname, val1 in flat1:
        if val1 == v1 and flat2.get(xpath) == v2:
            return (fname, xpath, _snippet_around(resp1, v1))
    return None


def _xpath_literal(value: str) -> str:
    if "'" not in value:
        return f"'{value}'"
    if '"' not in value:
        return f'"{value}"'
    parts = value.split("'")
    return "concat(" + ", \"'\", ".join(f"'{p}'" for p in parts) + ")"


def _is_boilerplate_resp_header(header_name: str) -> bool:
    hl = header_name.strip().lower()
    return hl in _BOILERPLATE_RESPONSE_HEADERS or hl.startswith("access-control-")


def _has_token_boundary(haystack: str, needle: str) -> bool:
    if not needle:
        return False
    return bool(re.search(rf"(?<![A-Za-z0-9_.-]){re.escape(needle)}(?![A-Za-z0-9_.-])", haystack))


def _search_headers_response(
    headers1: dict[str, str],
    headers2: dict[str, str],
    v1: str,
    v2: str,
    *,
    skip_boilerplate: bool = False,
    require_boundary: bool = False,
) -> tuple[str, str] | None:
    h2_ci = {k.lower(): v for k, v in headers2.items()}
    for hk, hv1 in headers1.items():
        if skip_boilerplate and _is_boilerplate_resp_header(hk):
            continue
        matched1 = _has_token_boundary(hv1, v1) if require_boundary else (v1 in hv1)
        if matched1:
            hv2 = h2_ci.get(hk.lower(), "")
            matched2 = _has_token_boundary(hv2, v2) if require_boundary else (v2 in hv2)
            if matched2:
                return (hk, f"{hk}: {hv1}")
    return None


def _search_structured_kv_in_body(
    resp1: str,
    resp2: str,
    v1: str,
    v2: str,
) -> tuple[str, str] | None:
    """Match key-value pairs in `<script>` JS, embedded JSON, URL query links, or KV lines."""
    if not resp1 or not resp2 or v1 not in resp1 or v2 not in resp2:
        return None
    ev1 = re.escape(v1)
    ev2 = re.escape(v2)
    patterns = [
        # JSON / JS object property or escaped JSON property
        (
            re.compile(rf'(?:\\?"|\')([A-Za-z0-9_.-]+)(?:\\?"|\')\s*:\s*(?:\\?"|\')({ev1})(?:\\?"|\')'),  # noqa: E501
            lambda k: re.compile(rf'(?:\\?"|\'){re.escape(k)}(?:\\?"|\')\s*:\s*(?:\\?"|\'){ev2}(?:\\?"|\')'),  # noqa: E501
        ),
        # Unquoted JS object property / assignment: key = "val" or key: "val"
        (
            re.compile(rf'\b([A-Za-z0-9_.$]+)\s*[:=]\s*["\']({ev1})["\']'),
            lambda k: re.compile(rf'\b{re.escape(k)}\s*[:=]\s*["\']{ev2}["\']'),
        ),
        # URL query param embedded inside response body/JSON/HTML
        (
            re.compile(rf'[?&]([A-Za-z0-9_.-]+)=({ev1})(?=[&"\'\s#\\<]|$)'),
            lambda k: re.compile(rf'[?&]{re.escape(k)}={ev2}(?=[&"\'\s#\\<]|$)'),
        ),
        # Plain-text KV line (`Auth_token: tok_123` or `csrf=AB12`)
        (
            re.compile(rf'(?:^|[\s;,&])([A-Za-z0-9_.-]+)\s*[:=]\s*({ev1})(?=$|[\s;,&"\'])'),
            lambda k: re.compile(rf'(?:^|[\s;,&]){re.escape(k)}\s*[:=]\s*{ev2}(?=$|[\s;,&"\'])'),
        ),
    ]
    for pat1, pat2_factory in patterns:
        for m in pat1.finditer(resp1):
            key = m.group(1)
            if pat2_factory(key).search(resp2):
                return (key.rsplit(".", 1)[-1], _snippet_around(resp1, v1))
    return None


def _search_single_response(
    req1: Request,
    req2: Request,
    v1: str,
    v2: str,
    allowed_encodings: list[str],
    *,
    allow_raw_text_fallback: bool = True,
    skip_boilerplate_headers: bool = False,
) -> tuple[str, str, str, str, str, str, str, str, float, bool, str, str] | None:
    """Search one earlier aligned response pair for `v1` and verify `v2` at the same place.

    Returns tuple:
    `(structure, scope_target, encoding, enc_v1, enc_v2, json_path, header_name, snippet, conf,
      confirmed_both, input_name, attr_name)`
    """
    variants1 = _encode_variants(v1, allowed_encodings)
    variants2 = dict(_encode_variants(v2, allowed_encodings))

    for enc, enc_v1 in variants1:
        enc_v2 = variants2.get(enc)
        if not enc_v2:
            continue

        # 1. JSON body
        j1 = _parse_json_safe(req1.response_data)
        j2 = _parse_json_safe(req2.response_data)
        if j1 is not None and j2 is not None:
            for jpath, _fname, jval in flatten_json(j1):
                if jval == enc_v1:
                    val2_at_path = _eval_simple_jsonpath(j2, jpath)
                    if val2_at_path == enc_v2:
                        conf = 0.98 if enc == "raw" else 0.92
                        return (
                            "json",
                            "body",
                            enc,
                            enc_v1,
                            enc_v2,
                            jpath,
                            "",
                            _snippet_around(req1.response_data, enc_v1),
                            conf,
                            True,
                            "",
                            "",
                        )

        # 2. XML / SOAP body
        xml_match = _search_xml_response(req1.response_data, req2.response_data, enc_v1, enc_v2)
        if xml_match is not None:
            fname, _xpath, snippet = xml_match
            conf = 0.95 if enc == "raw" else 0.89
            return (
                "xml",
                "body",
                enc,
                enc_v1,
                enc_v2,
                "",
                "",
                snippet,
                conf,
                True,
                fname,
                "",
            )

        # 3. HTML inputs / attributes / URL params in href/action
        html_match = _search_html_response(req1.response_data, req2.response_data, enc_v1, enc_v2)
        if html_match is not None:
            struct, iname, aname, snippet = html_match
            conf = 0.96 if enc == "raw" else 0.90
            return (
                struct,
                "body",
                enc,
                enc_v1,
                enc_v2,
                "",
                "",
                snippet,
                conf,
                True,
                iname,
                aname,
            )

        # 4. Response headers (Set-Cookie, Location, X-*, etc.)
        hdr_match = _search_headers_response(
            req1.response_headers,
            req2.response_headers,
            enc_v1,
            enc_v2,
            skip_boilerplate=skip_boilerplate_headers,
            require_boundary=skip_boilerplate_headers,
        )
        if hdr_match is not None:
            hname, snippet = hdr_match
            conf = 0.94 if enc == "raw" else 0.88
            return (
                "header",
                "headers",
                enc,
                enc_v1,
                enc_v2,
                "",
                hname,
                snippet,
                conf,
                True,
                "",
                "",
            )

        # 5. Structured JS / inline script / embedded URL / KV in body
        kv_match = _search_structured_kv_in_body(
            req1.response_data, req2.response_data, enc_v1, enc_v2
        )
        if kv_match is not None:
            kname, snippet = kv_match
            conf = 0.91 if enc == "raw" else 0.85
            return (
                "script_kv",
                "body",
                enc,
                enc_v1,
                enc_v2,
                "",
                "",
                snippet,
                conf,
                True,
                kname,
                "",
            )

        # 6. Generic substring match in body across both runs (differing runs only)
        if (
            allow_raw_text_fallback
            and enc_v1 in req1.response_data
            and enc_v2 in req2.response_data
        ):
            conf = 0.85 if enc == "raw" else 0.80
            return (
                "text",
                "body",
                enc,
                enc_v1,
                enc_v2,
                "",
                "",
                _snippet_around(req1.response_data, enc_v1),
                conf,
                True,
                "",
                "",
            )

    # Weak fallback: found only in Run 1 (cannot confirm in Run 2 at same spot)
    if allow_raw_text_fallback and v1 in req1.response_data:
        return (
            "text",
            "body",
            "raw",
            v1,
            v2,
            "",
            "",
            _snippet_around(req1.response_data, v1),
            0.45,
            False,
            "",
            "",
        )
    return None


def _is_high_signal_static_match(
    diff: Diff,
    structure: str,
    json_path: str,
    header_name: str,
    input_name: str,
    corr_settings: CorrelationSettings,
) -> bool:
    """Distinguish likely daily/frozen dynamic tokens from plain static UI words."""
    if structure in {"html_input", "header"} or diff.location == ValueLocation.HEADER:
        return True
    pats = corr_settings.dynamic_field_patterns
    if is_dynamic_field_name(diff.field_name, pats):
        return True
    src_hint = json_path.rsplit(".", 1)[-1] if json_path else (input_name or header_name)
    if src_hint and is_dynamic_field_name(src_hint, pats):
        return True
    if has_dynamic_value_shape(diff.run1_value, diff.location, diff.field_name):
        return True
    return is_date_value(diff.run1_value) is not None


def find_sources(
    diffs: list[Diff],
    aligned_pairs: list[AlignmentPair],
    diff_config: DiffConfig | None = None,
    allowed_encodings: list[str] | None = None,
    *,
    corr_settings: CorrelationSettings | None = None,
) -> tuple[list[Diff], list[SourceCandidate]]:
    """Locate nearest earlier server sources for candidate diffs and finalize classifications.

    - Searches aligned pairs strictly BEFORE each diff's pair index, walking backwards
      so the nearest earlier response wins.
    - Enforces `min_value_length` when a short value is NOT confirmed by both runs.
    - Supports both differing values and same-across-runs (`v1 == v2`) structured server tokens.
    """
    cfg = diff_config or DiffConfig()
    c_cfg = corr_settings or CorrelationSettings()
    encodings = allowed_encodings or ["raw", "url", "html"]

    pair_by_index = {p.pair_index: p for p in aligned_pairs}
    ordered_pairs = [
        p
        for p in sorted(aligned_pairs, key=lambda item: item.pair_index)
        if p.run1_request is not None and p.run2_request is not None
    ]

    updated_diffs: list[Diff] = []
    sources: list[SourceCandidate] = []

    for diff in diffs:
        if diff.ignored or diff.classification == DiffClassification.USER_INPUT:
            updated_diffs.append(diff)
            continue

        cur_pair = pair_by_index.get(diff.pair_index)
        if cur_pair is None:
            updated_diffs.append(diff)
            continue

        is_same_val = diff.run1_value == diff.run2_value

        # Search strictly earlier pairs in reverse order (nearest earlier response first)
        earlier_pairs = [
            p for p in ordered_pairs if p.pair_index < diff.pair_index
        ]
        earlier_pairs.reverse()

        found: (
            tuple[
                AlignmentPair,
                tuple[str, str, str, str, str, str, str, str, float, bool, str, str],
            ]
            | None
        ) = None
        fallback_single_run: (
            tuple[
                AlignmentPair,
                tuple[str, str, str, str, str, str, str, str, float, bool, str, str],
            ]
            | None
        ) = None

        for ep in earlier_pairs:
            assert ep.run1_request is not None and ep.run2_request is not None
            hit = _search_single_response(
                ep.run1_request,
                ep.run2_request,
                diff.run1_value,
                diff.run2_value,
                encodings,
                allow_raw_text_fallback=not is_same_val,
                skip_boilerplate_headers=is_same_val,
            )
            if hit is not None:
                confirmed_both = hit[9]
                if confirmed_both:
                    found = (ep, hit)
                    break
                if fallback_single_run is None:
                    fallback_single_run = (ep, hit)

        chosen = found or fallback_single_run
        if chosen is not None:
            ep, hit = chosen
            assert ep.run1_request is not None
            (
                structure,
                scope_target,
                enc,
                enc_v1,
                enc_v2,
                jpath,
                hname,
                snippet,
                conf,
                confirmed_both,
                iname,
                aname,
            ) = hit

            is_short = max(len(diff.run1_value), len(diff.run2_value)) < cfg.min_value_length
            if is_short and not confirmed_both:
                updated_diffs.append(
                    diff.model_copy(
                        update={
                            "ignored": True,
                            "ignore_reason": (
                                f"Length < min_value_length ({cfg.min_value_length}) and "
                                "not confirmed by both runs"
                            ),
                        }
                    )
                )
                continue

            high_signal = (
                True
                if not is_same_val
                else _is_high_signal_static_match(diff, structure, jpath, hname, iname, c_cfg)
            )
            same_note = " — same value in both runs" if is_same_val else ""
            new_diff = diff.model_copy(
                update={
                    "classification": DiffClassification.SERVER_GENERATED,
                    "suggested_function": None,
                    "ignored": False,
                    "ignore_reason": "",
                    "reason": (
                        f"Found in earlier response [{ep.run1_request.index}] "
                        f"{ep.run1_request.method} {ep.run1_request.path} "
                        f"({structure}, {enc}{same_note})"
                    ),
                }
            )
            updated_diffs.append(new_diff)
            sources.append(
                SourceCandidate(
                    diff=new_diff,
                    source_request_index=ep.run1_request.index,
                    source_pair_index=ep.pair_index,
                    source_request_label=ep.run1_request.label,
                    structure=structure,
                    scope_target=scope_target,
                    encoding=enc,
                    encoded_val1=enc_v1,
                    encoded_val2=enc_v2,
                    json_path=jpath,
                    header_name=hname,
                    attr_name=aname,
                    input_name=iname,
                    context_snippet=snippet,
                    confidence=conf if high_signal else min(conf, 0.72),
                    confirmed_both_runs=confirmed_both,
                    is_same_value=is_same_val,
                    high_signal_static=high_signal,
                )
            )
            continue

        # No server source found
        if is_same_val and diff.classification != DiffClassification.CLIENT_GENERATED:
            updated_diffs.append(
                diff.model_copy(
                    update={
                        "ignored": True,
                        "ignore_reason": (
                            "Same value in both runs with no earlier structured server source"
                        ),
                    }
                )
            )
            continue

        is_short = max(len(diff.run1_value), len(diff.run2_value)) < cfg.min_value_length
        if is_short and diff.classification != DiffClassification.CLIENT_GENERATED:
            updated_diffs.append(
                diff.model_copy(
                    update={
                        "ignored": True,
                        "ignore_reason": (
                            f"Length < min_value_length ({cfg.min_value_length}) and "
                            "no source found in either run"
                        ),
                    }
                )
            )
        else:
            if diff.classification == DiffClassification.UNKNOWN:
                updated_diffs.append(
                    diff.model_copy(
                        update={"reason": "No matching earlier server response; needs review."}
                    )
                )
            else:
                updated_diffs.append(diff)

    return updated_diffs, sources
