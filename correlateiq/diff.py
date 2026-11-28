"""Step 4: Field-level diffing and initial classification across aligned pairs."""

from __future__ import annotations

import json
import re
from difflib import SequenceMatcher
from typing import Any

from lxml import etree

from correlateiq.config import DiffConfig
from correlateiq.model import (
    AlignmentPair,
    BodyType,
    Diff,
    DiffClassification,
    Request,
    UserInputRow,
    ValueLocation,
)

_EPOCH_10_RE = re.compile(r"^1[5-9]\d{8}$")
_EPOCH_13_RE = re.compile(r"^1[5-9]\d{11}$")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}")
_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE
)
_RANDOM_HEX_RE = re.compile(r"^[0-9a-f]{12,}$", re.IGNORECASE)
_RANDOM_ALNUM_RE = re.compile(r"^(?=.*[a-zA-Z])(?=.*\d)[A-Za-z0-9_-]{12,}$")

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
_CLOCK_HHMM_RE = re.compile(r"^\d{2}:\d{2}(?::\d{2})?$")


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


def suggest_client_function(val1: str, val2: str) -> tuple[str, str] | None:
    """Detect client-generated timestamps, UUIDs, or random strings and suggest JMeter functions."""
    if _EPOCH_13_RE.match(val1) and _EPOCH_13_RE.match(val2):
        return "${__time(,)}", "13-digit epoch millisecond timestamp detected"
    if _EPOCH_10_RE.match(val1) and _EPOCH_10_RE.match(val2):
        return "${__time(/1000,)}", "10-digit epoch second timestamp detected"
    if _ISO_DATE_RE.match(val1) and _ISO_DATE_RE.match(val2):
        return (
            "${__time(yyyy-MM-dd'T'HH:mm:ss'Z',)}",
            "ISO-8601 timestamp detected",
        )
    if _CLOCK_HHMM_RE.match(val1) and _CLOCK_HHMM_RE.match(val2):
        fmt = "HH:mm:ss" if len(val1) == 8 else "HH:mm"
        return f"${{__time({fmt},)}}", "Clock time value detected"
    if _UUID_RE.match(val1) and _UUID_RE.match(val2):
        return "${__UUID()}", "UUID v4/client identifier detected"
    if (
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

    diffs: list[tuple[str, str, str, str]] = []
    for key in order:
        if key in map2:
            v1, v2 = map1[key], map2[key]
            if v1 != v2:
                k, occ = key
                fpath = k if occ == 0 else f"{k}[{occ}]"
                diffs.append((k, fpath, v1, v2))
    return diffs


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
                raw_candidates.append(
                    (ValueLocation.HEADER, orig_k, f"header.{orig_k}", v1, v2)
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

        # Check client-generated patterns
        client_hint = suggest_client_function(v1, v2)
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
