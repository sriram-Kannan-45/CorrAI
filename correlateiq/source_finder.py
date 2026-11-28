"""Step 5: Locate server-generated dynamic values in earlier responses across both runs."""

from __future__ import annotations

import base64
import html
import json
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, quote_plus

from lxml import html as lxml_html

from correlateiq.config import DiffConfig
from correlateiq.diff import flatten_json
from correlateiq.model import (
    AlignmentPair,
    Diff,
    DiffClassification,
    Request,
)


@dataclass(frozen=True)
class SourceCandidate:
    """Confirmed or candidate server response source for a differing value."""

    diff: Diff
    source_request_index: int
    source_pair_index: int
    source_request_label: str
    structure: str  # json | html_input | html_attr | header | text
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
        for attr, aval in el1.attrib.items():
            if aval == v1:
                tag = el1.tag
                key_attr = "name" if "name" in el1.attrib else ("id" if "id" in el1.attrib else "")
                if key_attr:
                    kval = el1.attrib[key_attr]
                    for el2 in doc2.xpath(f".//{tag}[@{key_attr}={_xpath_literal(kval)}]"):
                        if el2.get(attr) == v2:
                            return ("html_attr", kval, attr, _snippet_around(resp1, v1))
    return None


def _xpath_literal(value: str) -> str:
    if "'" not in value:
        return f"'{value}'"
    if '"' not in value:
        return f'"{value}"'
    parts = value.split("'")
    return "concat(" + ", \"'\", ".join(f"'{p}'" for p in parts) + ")"


def _search_headers_response(
    headers1: dict[str, str],
    headers2: dict[str, str],
    v1: str,
    v2: str,
) -> tuple[str, str] | None:
    h2_ci = {k.lower(): v for k, v in headers2.items()}
    for hk, hv1 in headers1.items():
        if v1 in hv1:
            hv2 = h2_ci.get(hk.lower(), "")
            if v2 in hv2:
                return (hk, f"{hk}: {hv1}")
    return None


def _search_single_response(
    req1: Request,
    req2: Request,
    v1: str,
    v2: str,
    allowed_encodings: list[str],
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

        # 2. HTML inputs / attributes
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

        # 3. Response headers (Set-Cookie, Location, X-*, etc.)
        hdr_match = _search_headers_response(
            req1.response_headers, req2.response_headers, enc_v1, enc_v2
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

        # 4. Generic substring match in body across both runs
        if enc_v1 in req1.response_data and enc_v2 in req2.response_data:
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
    if v1 in req1.response_data:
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


def find_sources(
    diffs: list[Diff],
    aligned_pairs: list[AlignmentPair],
    diff_config: DiffConfig | None = None,
    allowed_encodings: list[str] | None = None,
) -> tuple[list[Diff], list[SourceCandidate]]:
    """Locate nearest earlier server sources for candidate diffs and finalize classifications.

    - Searches aligned pairs strictly BEFORE each diff's pair index, walking backwards
      so the nearest earlier response wins.
    - Enforces `min_value_length` when a short value is NOT confirmed by both runs.
    """
    cfg = diff_config or DiffConfig()
    encodings = allowed_encodings or ["raw", "url", "html", "base64"]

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

            new_diff = diff.model_copy(
                update={
                    "classification": DiffClassification.SERVER_GENERATED,
                    "suggested_function": None,
                    "ignored": False,
                    "ignore_reason": "",
                    "reason": (
                        f"Found in earlier response [{ep.run1_request.index}] "
                        f"{ep.run1_request.method} {ep.run1_request.path} ({structure}, {enc})"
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
                    confidence=conf,
                    confirmed_both_runs=confirmed_both,
                )
            )
            continue

        # No server source found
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
