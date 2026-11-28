"""Step 6: Build and validate JMeter extractors and substitute usages with ${var}."""

from __future__ import annotations

import json
import re
from urllib.parse import quote, quote_plus

from correlateiq.config import DiffConfig
from correlateiq.model import (
    AlignmentPair,
    BodyType,
    Correlation,
    CorrelationStatus,
    Diff,
    DiffClassification,
    ExtractorType,
    Request,
    ValueLocation,
)
from correlateiq.source_finder import SourceCandidate, _eval_simple_jsonpath

_SENSITIVE_DEFAULT_TOKENS = frozenset({"password", "passwd", "pwd", "secret", "authorization"})


def to_camel_var_name(raw_field: str, prefix: str = "DC_") -> str:
    """Convert a field or header name into a prefixed camelCase JMeter correlation variable."""
    stripped = raw_field.strip()
    if stripped.startswith(("DC_", "DP_")):
        stripped = stripped[3:]
    cleaned = re.sub(r"[^a-zA-Z0-9]+", " ", stripped).strip()
    if not cleaned:
        return f"{prefix}dynVar"
    parts = cleaned.split()
    first = parts[0]
    first_norm = first.lower() if first.isupper() else (first[:1].lower() + first[1:])
    camel = first_norm + "".join(p[:1].upper() + p[1:] for p in parts[1:])
    if camel.lower() in {"csrf", "xsrf", "csrftoken", "xsrftoken"}:
        camel = "csrfToken"
    elif camel[0].isdigit():
        camel = "var" + camel
    return f"{prefix}{camel}"


def _allocate_var_name(base_name: str, used_names: set[str]) -> str:
    if base_name not in used_names:
        used_names.add(base_name)
        return base_name
    suffix = 2
    while f"{base_name}{suffix}" in used_names:
        suffix += 1
    unique = f"{base_name}{suffix}"
    used_names.add(unique)
    return unique


def _format_raw_headers(headers: dict[str, str]) -> str:
    lines: list[str] = []
    for k, v in headers.items():
        for part in v.splitlines():
            lines.append(f"{k}: {part}")
    return "\n".join(lines)


def _build_shortest_unique_regex(
    text1: str,
    val1: str,
    text2: str,
    val2: str,
    *,
    header_name: str = "",
    input_name: str = "",
) -> tuple[str, int] | None:
    """Build shortest left/right regex matching `val1` in `text1` and `val2` in `text2`."""
    if header_name:
        for line in text1.splitlines():
            if line.lower().startswith(header_name.lower() + ":") and val1 in line:
                idx = line.find(val1)
                left_full = line[:idx]
                right_full = line[idx + len(val1) :]
                left = left_full[-min(len(left_full), 32) :]
                if not left.lower().startswith(header_name.lower()):
                    left = f"{header_name}:\\s*.*?" + re.escape(left[-8:])
                else:
                    left = re.escape(left)
                right_ch = right_full[:1]
                capture = f"([^{re.escape(right_ch)}\\r\\n]+)" if right_ch else r"([^\r\n]+)"
                pattern = left + capture + (re.escape(right_ch) if right_ch else "")
                if (
                    _regex_extract(text1, pattern, 1) == val1
                    and _regex_extract(text2, pattern, 1) == val2
                ):
                    return pattern, 1

    # Prefer explicit HTML input/attribute anchor when input_name is known
    if input_name:
        escaped_name = re.escape(input_name)
        for pat in (
            rf'name=["\']{escaped_name}["\'][^>]*?value=["\']([^"\']+)["\']',
            rf'id=["\']{escaped_name}["\'][^>]*?value=["\']([^"\']+)["\']',
            rf'value=["\']([^"\']+)["\'][^>]*?name=["\']{escaped_name}["\']',
        ):
            m1 = _regex_all_matches(text1, pat)
            if val1 in m1:
                m_num = m1.index(val1) + 1
                if _regex_extract(text2, pat, m_num) == val2:
                    return pat, m_num

    # General shortest unique boundary search around first occurrence in text1
    pos1 = text1.find(val1)
    if pos1 < 0:
        return None

    right_delim = text1[pos1 + len(val1) : pos1 + len(val1) + 1]
    capture = f"([^{re.escape(right_delim)}]+)" if right_delim else "(.+?)"

    for left_len in range(6, min(64, pos1) + 1, 2):
        left_raw = text1[pos1 - left_len : pos1]
        for right_len in (1, 2, 4, 6, 8):
            right_raw = text1[pos1 + len(val1) : pos1 + len(val1) + right_len]
            if not right_raw:
                continue
            pattern = re.escape(left_raw) + capture + re.escape(right_raw)
            # Determine match number in text1
            matches1 = _regex_all_matches(text1, pattern)
            if val1 in matches1:
                m_num = matches1.index(val1) + 1
                if _regex_extract(text2, pattern, m_num) == val2:
                    return pattern, m_num

    # Fallback: try greedy attribute/token anchor if left_len starts smaller
    for left_len in range(4, min(80, pos1) + 1):
        left_raw = text1[pos1 - left_len : pos1]
        right_raw = text1[pos1 + len(val1) : pos1 + len(val1) + 1]
        if not right_raw:
            continue
        pattern = re.escape(left_raw) + capture + re.escape(right_raw)
        matches1 = _regex_all_matches(text1, pattern)
        if val1 in matches1:
            m_num = matches1.index(val1) + 1
            if _regex_extract(text2, pattern, m_num) == val2:
                return pattern, m_num

    return None


def _regex_all_matches(text: str, pattern: str) -> list[str]:
    try:
        compiled = re.compile(pattern)
    except re.error:
        return []
    out: list[str] = []
    for m in compiled.finditer(text):
        out.append(m.group(1) if m.lastindex and m.lastindex >= 1 else m.group(0))
    return out


def _regex_extract(text: str, pattern: str, match_number: int = 1) -> str | None:
    matches = _regex_all_matches(text, pattern)
    if match_number <= 0 or match_number > len(matches):
        return None
    return matches[match_number - 1]


def validate_extractor(
    *,
    extractor_type: ExtractorType,
    expression: str,
    match_number: int,
    scope_target: str,
    source_req1: Request,
    source_req2: Request,
    expected_run1: str,
    expected_run2: str,
) -> bool:
    """Mandatory validation: expression must extract expected values from BOTH Run 1 and Run 2."""
    if not expression:
        return False

    if extractor_type == ExtractorType.JSON:
        try:
            j1 = json.loads(source_req1.response_data)
            j2 = json.loads(source_req2.response_data)
        except json.JSONDecodeError:
            return False
        got1 = _eval_simple_jsonpath(j1, expression)
        got2 = _eval_simple_jsonpath(j2, expression)
        return got1 == expected_run1 and got2 == expected_run2

    if extractor_type == ExtractorType.REGEX:
        target1 = (
            _format_raw_headers(source_req1.response_headers)
            if scope_target == "headers"
            else source_req1.response_data
        )
        target2 = (
            _format_raw_headers(source_req2.response_headers)
            if scope_target == "headers"
            else source_req2.response_data
        )
        got1 = _regex_extract(target1, expression, match_number)
        got2 = _regex_extract(target2, expression, match_number)
        return got1 == expected_run1 and got2 == expected_run2

    return False


def _replace_value_in_request(
    req: Request,
    raw_val: str,
    replacement: str,
    location_hint: ValueLocation | None = None,
) -> Request:
    """Replace literal `raw_val` (and URL-encoded form if needed) in request fields."""
    if not raw_val:
        return req

    variants = [raw_val]
    q_val = quote(raw_val, safe="")
    qp_val = quote_plus(raw_val)
    for v in (q_val, qp_val):
        if v != raw_val and v not in variants:
            variants.append(v)

    def _sub(text: str) -> str:
        out = text
        for v in variants:
            if v in out:
                out = out.replace(v, replacement)
        return out

    new_path = _sub(req.path)
    new_query = [(k, _sub(v)) for k, v in req.query_params]
    new_form = [(k, _sub(v)) for k, v in req.form_params]
    new_headers = {k: _sub(v) for k, v in req.request_headers.items()}
    new_body = _sub(req.body) if req.body else req.body
    new_raw_url = _sub(req.raw_url) if req.raw_url else req.raw_url

    # For JSON bodies, ensure numeric unquoted values don't produce invalid JSON?
    # Note: In JMeter HTTP Request raw body, `${orderId}` is valid template text even unquoted.
    if req.body_type == BodyType.JSON and location_hint == ValueLocation.BODY_JSON:
        new_body = _sub(req.body)

    return req.model_copy(
        update={
            "path": new_path,
            "query_params": new_query,
            "form_params": new_form,
            "request_headers": new_headers,
            "body": new_body,
            "raw_url": new_raw_url,
        }
    )


def build_and_validate_correlations(
    sources: list[SourceCandidate],
    all_diffs: list[Diff],
    aligned_pairs: list[AlignmentPair],
    run1_requests: list[Request],
    diff_config: DiffConfig | None = None,
) -> tuple[list[Correlation], list[Request]]:
    """Build validated extractors, create review items, and replace ${var} in later requests."""
    _ = diff_config or DiffConfig()
    pair_by_idx = {p.pair_index: p for p in aligned_pairs}

    # Group server sources that share the same (source_request_index, structure, json_path/val)
    grouped: dict[tuple[int, str, str, str], list[SourceCandidate]] = {}
    for cand in sources:
        key = (
            cand.source_request_index,
            cand.structure,
            cand.json_path or cand.header_name or cand.diff.field_name,
            cand.diff.run1_value,
        )
        grouped.setdefault(key, []).append(cand)

    used_var_names: set[str] = set()
    correlations: list[Correlation] = []
    updated_requests = [r.model_copy(deep=True) for r in run1_requests]

    for idx, (_key, cands) in enumerate(grouped.items()):
        primary = cands[0]
        src_pair = pair_by_idx.get(primary.source_pair_index)
        if src_pair is None or src_pair.run1_request is None or src_pair.run2_request is None:
            continue
        src_r1 = src_pair.run1_request
        src_r2 = src_pair.run2_request

        base_var = to_camel_var_name(
            primary.json_path.rsplit(".", 1)[-1]
            if primary.json_path
            else primary.diff.field_name
        )
        var_name = _allocate_var_name(base_var, used_var_names)
        default_val = f"NOT_FOUND_{var_name}"

        extractor_type: ExtractorType
        expression = ""
        match_number = 1

        if primary.structure == "json" and primary.json_path:
            extractor_type = ExtractorType.JSON
            expression = primary.json_path
            match_number = 1
        else:
            extractor_type = ExtractorType.REGEX
            target1 = (
                _format_raw_headers(src_r1.response_headers)
                if primary.scope_target == "headers"
                else src_r1.response_data
            )
            target2 = (
                _format_raw_headers(src_r2.response_headers)
                if primary.scope_target == "headers"
                else src_r2.response_data
            )
            built = _build_shortest_unique_regex(
                target1,
                primary.encoded_val1,
                target2,
                primary.encoded_val2,
                header_name=primary.header_name,
                input_name=primary.input_name,
            )
            if built is not None:
                expression, match_number = built

        validated = validate_extractor(
            extractor_type=extractor_type,
            expression=expression,
            match_number=match_number,
            scope_target=primary.scope_target,
            source_req1=src_r1,
            source_req2=src_r2,
            expected_run1=primary.encoded_val1,
            expected_run2=primary.encoded_val2,
        )

        # Extractor must be placed BEFORE the first use
        usage_indices = sorted({c.diff.run1_request_index for c in cands})
        valid_order = all(primary.source_request_index < u for u in usage_indices)
        is_approved = validated and valid_order and primary.confirmed_both_runs

        status = CorrelationStatus.APPROVED if is_approved else CorrelationStatus.NEEDS_REVIEW
        reason = primary.diff.reason
        if not validated:
            reason = f"{reason} (Extractor validation failed across both runs; needs review.)"
        elif not valid_order:
            reason = f"{reason} (Source request is not strictly before usage; needs review.)"

        corr = Correlation(
            id=f"corr_{idx}",
            var_name=var_name,
            correlation_type="correlation",
            source_request_index=primary.source_request_index,
            source_request_label=primary.source_request_label,
            extractor_type=extractor_type,
            expression=expression,
            match_number=match_number,
            default_value=default_val,
            scope_target=primary.scope_target,
            encoding=primary.encoding,
            sample_run1=primary.diff.run1_value,
            sample_run2=primary.diff.run2_value,
            used_in_requests=usage_indices,
            confidence=primary.confidence if validated else min(primary.confidence, 0.5),
            validated=validated,
            status=status,
            reason=reason,
            context_snippet=primary.context_snippet,
        )
        correlations.append(corr)

        if status == CorrelationStatus.APPROVED:
            token = f"${{{var_name}}}"
            for u_idx in usage_indices:
                if u_idx > primary.source_request_index and u_idx < len(updated_requests):
                    updated_requests[u_idx] = _replace_value_in_request(
                        updated_requests[u_idx],
                        primary.diff.run1_value,
                        token,
                    )

    # Also add CLIENT_GENERATED and UNKNOWN diffs as NEEDS_REVIEW items
    for diff in all_diffs:
        if diff.ignored:
            continue
        if diff.classification == DiffClassification.CLIENT_GENERATED:
            var_name = _allocate_var_name(to_camel_var_name(diff.field_name), used_var_names)
            correlations.append(
                Correlation(
                    id=f"func_{diff.id}",
                    var_name=var_name,
                    correlation_type="function",
                    source_request_index=None,
                    source_request_label="",
                    extractor_type=None,
                    expression=diff.suggested_function or "",
                    sample_run1=diff.run1_value,
                    sample_run2=diff.run2_value,
                    used_in_requests=[diff.run1_request_index],
                    confidence=0.65,
                    validated=False,
                    status=CorrelationStatus.NEEDS_REVIEW,
                    reason=diff.reason,
                    suggested_function=diff.suggested_function,
                )
            )
        elif diff.classification == DiffClassification.UNKNOWN:
            var_name = _allocate_var_name(to_camel_var_name(diff.field_name), used_var_names)
            correlations.append(
                Correlation(
                    id=f"unk_{diff.id}",
                    var_name=var_name,
                    correlation_type="unknown",
                    source_request_index=None,
                    source_request_label="",
                    extractor_type=None,
                    expression="",
                    sample_run1=diff.run1_value,
                    sample_run2=diff.run2_value,
                    used_in_requests=[diff.run1_request_index],
                    confidence=0.0,
                    validated=False,
                    status=CorrelationStatus.NEEDS_REVIEW,
                    reason=diff.reason or "Unknown dynamic value; no source found.",
                )
            )

    return correlations, updated_requests


def apply_approved_correlations(
    correlations: list[Correlation],
    run1_requests: list[Request],
) -> list[Request]:
    """Re-apply only APPROVED correlations (and approved function replacements) onto requests.

    Used during `/regenerate` after user approvals/edits in the UI.
    """
    updated = [r.model_copy(deep=True) for r in run1_requests]
    for corr in correlations:
        if corr.status != CorrelationStatus.APPROVED:
            continue
        if corr.correlation_type == "correlation":
            if corr.source_request_index is None:
                continue
            replacement = f"${{{corr.var_name}}}"
            for u_idx in corr.used_in_requests:
                if u_idx > corr.source_request_index and 0 <= u_idx < len(updated):
                    updated[u_idx] = _replace_value_in_request(
                        updated[u_idx], corr.sample_run1, replacement
                    )
        elif corr.correlation_type == "function" and corr.expression:
            for u_idx in corr.used_in_requests:
                if 0 <= u_idx < len(updated):
                    updated[u_idx] = _replace_value_in_request(
                        updated[u_idx], corr.sample_run1, corr.expression
                    )
    return updated


def mask_value(value: str, field_name: str = "", *, mask_enabled: bool = True, prefix_chars: int = 3) -> str:  # noqa: E501
    """Mask sensitive values by showing at most `prefix_chars` characters plus `***`."""
    if not mask_enabled or not value:
        return value
    if len(value) <= prefix_chars:
        return "***"
    return f"{value[:prefix_chars]}***"


def is_sensitive_field(field_name: str, patterns: list[str] | None = None) -> bool:
    """Check whether a field/variable name matches sensitive patterns."""
    pats = patterns or list(_SENSITIVE_DEFAULT_TOKENS)
    lower = field_name.lower()
    return any(p.lower() in lower for p in pats)


def sanitize_any_text(text: str, sensitive_values: list[str], mask_prefix: int = 3) -> str:
    """Mask occurrences of known sensitive values inside a log or report snippet."""
    out = text
    for val in sensitive_values:
        if val and val in out:
            out = out.replace(val, mask_value(val, mask_enabled=True, prefix_chars=mask_prefix))
    return out


def validate_correlation_edit(
    corr: Correlation,
    run1_requests: list[Request],
    run2_requests: list[Request],
) -> Correlation:
    """Re-validate a user-edited correlation expression against Run 1 and Run 2 sources."""
    if corr.correlation_type != "correlation" or corr.source_request_index is None:
        return corr
    if corr.extractor_type is None:
        return corr
    idx = corr.source_request_index
    if idx < 0 or idx >= len(run1_requests) or idx >= len(run2_requests):
        return corr.model_copy(
            update={"validated": False, "status": CorrelationStatus.NEEDS_REVIEW}
        )

    ok = validate_extractor(
        extractor_type=corr.extractor_type,
        expression=corr.expression,
        match_number=corr.match_number,
        scope_target=corr.scope_target,
        source_req1=run1_requests[idx],
        source_req2=run2_requests[idx],
        expected_run1=corr.sample_run1,
        expected_run2=corr.sample_run2,
    )
    return corr.model_copy(
        update={
            "validated": ok,
            "default_value": f"NOT_FOUND_{corr.var_name}",
            "confidence": 0.95 if ok else 0.4,
            "status": (
                CorrelationStatus.APPROVED
                if ok and corr.status != CorrelationStatus.REJECTED
                else (
                    CorrelationStatus.REJECTED
                    if corr.status == CorrelationStatus.REJECTED
                    else CorrelationStatus.NEEDS_REVIEW
                )
            ),
        }
    )
