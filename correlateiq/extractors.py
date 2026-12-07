"""Step 6: Build and validate JMeter extractors and substitute usages with ${var}."""

from __future__ import annotations

import json
import re
from urllib.parse import quote, quote_plus

from lxml import html as lxml_html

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


def _split_identifier_words(text: str) -> list[str]:
    """Split camelCase, PascalCase, acronyms, and delimited identifiers into lowercase words."""
    spaced = re.sub(r"[^a-zA-Z0-9]+", " ", text).strip()
    if not spaced:
        return []
    words: list[str] = []
    for chunk in spaced.split():
        s1 = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", chunk)
        s2 = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", s1)
        words.extend(part.lower() for part in s2.split() if part)
    return words


def to_snake_var_name(raw_field: str, prefix: str = "dc_") -> str:
    """Convert a field or header name into a lowercase snake_case JMeter variable."""
    norm_prefix = prefix.lower()
    stripped = raw_field.strip()
    if stripped.lower().startswith(("dc_", "dp_")):
        stripped = stripped[3:]
    words = _split_identifier_words(stripped)
    if not words:
        return f"{norm_prefix}dyn_var"
    snake = "_".join(words)
    if snake in {"csrf", "xsrf", "csrftoken", "xsrftoken"}:
        snake = "csrf_token"
    elif snake[0].isdigit():
        snake = "var_" + snake
    return f"{norm_prefix}{snake}"


def to_camel_var_name(raw_field: str, prefix: str = "dc_") -> str:
    """Backward-compatible alias formatting lowercase snake_case JMeter variables."""
    return to_snake_var_name(raw_field, prefix=prefix)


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
                right_ch = right_full[:1]
                capture = f"([^{re.escape(right_ch)}\\r\\n]+)" if right_ch else r"([^\r\n]+)"
                right_esc = re.escape(right_ch) if right_ch else ""
                for anchor_len in (min(len(left_full), 32), 24, 16, 8, len(left_full)):
                    left = left_full[-min(len(left_full), anchor_len) :]
                    if not left.lower().startswith(header_name.lower()):
                        left_pat = f"{re.escape(header_name)}:\\s*.*?" + re.escape(left)
                    else:
                        left_pat = re.escape(left)
                    pattern = left_pat + capture + right_esc
                    matches1 = _regex_all_matches(text1, pattern)
                    if val1 in matches1:
                        m_num = matches1.index(val1) + 1
                        if _regex_extract(text2, pattern, m_num) == val2:
                            return pattern, m_num

    # Prefer explicit HTML/XML/JS/URL anchor when input_name is known
    if input_name:
        escaped_name = re.escape(input_name)
        for pat in (
            rf'name=["\']{escaped_name}["\'][^>]*?value=["\']([^"\']+)["\']',
            rf'id=["\']{escaped_name}["\'][^>]*?value=["\']([^"\']+)["\']',
            rf'value=["\']([^"\']+)["\'][^>]*?name=["\']{escaped_name}["\']',
            rf'<{escaped_name}(?:\s[^>]*)?>([^<]+)</{escaped_name}>',
            rf'(?:\\?"|\'){escaped_name}(?:\\?"|\')\s*:\s*(?:\\?"|\')([^"\'\\]+)(?:\\?"|\')',
            rf'\b{escaped_name}\s*[:=]\s*["\']([^"\']+)["\']',
            rf'[?&]{escaped_name}=([^&"\'\s#\\<]+)',
        ):
            m1 = _regex_all_matches(text1, pat)
            if val1 in m1:
                m_num = m1.index(val1) + 1
                if _regex_extract(text2, pat, m_num) == val2:
                    return pat, m_num

    # General shortest unique boundary search across occurrences of val1 in text1
    search_start = 0
    while True:
        pos1 = text1.find(val1, search_start)
        if pos1 < 0:
            break
        search_start = pos1 + 1

        right_delim = text1[pos1 + len(val1) : pos1 + len(val1) + 1]
        capture = f"([^{re.escape(right_delim)}]+)" if right_delim else "(.+?)"

        for left_len in range(6, min(64, pos1) + 1, 2):
            left_raw = text1[pos1 - left_len : pos1]
            for right_len in (1, 2, 4, 6, 8):
                right_raw = text1[pos1 + len(val1) : pos1 + len(val1) + right_len]
                if not right_raw:
                    continue
                pattern = re.escape(left_raw) + capture + re.escape(right_raw)
                matches1 = _regex_all_matches(text1, pattern)
                if val1 in matches1:
                    m_num = matches1.index(val1) + 1
                    if _regex_extract(text2, pattern, m_num) == val2:
                        return pattern, m_num

        # Fallback: try smaller left boundary down to 2 chars (e.g. `<id>`)
        for left_len in range(2, min(80, pos1) + 1):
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


def _boundary_all_matches(text: str, left_boundary: str, right_boundary: str) -> list[str]:
    """Match Apache JMeter BoundaryExtractor semantics for non-empty left/right boundaries."""
    if not text or not left_boundary or not right_boundary:
        return []
    matches: list[str] = []
    pos = 0
    lb_len = len(left_boundary)
    rb_len = len(right_boundary)
    while True:
        l_idx = text.find(left_boundary, pos)
        if l_idx < 0:
            break
        val_start = l_idx + lb_len
        r_idx = text.find(right_boundary, val_start)
        if r_idx < 0:
            break
        matches.append(text[val_start:r_idx])
        pos = r_idx + rb_len
    return matches


def _boundary_extract(
    text: str, left_boundary: str, right_boundary: str, match_number: int = 1
) -> str | None:
    matches = _boundary_all_matches(text, left_boundary, right_boundary)
    if match_number <= 0 or match_number > len(matches):
        return None
    return matches[match_number - 1]


_CSS_SEGMENT_RE = re.compile(
    r"^(?P<tag>[a-zA-Z0-9_*-]+)?(?P<preds>(?:#[A-Za-z0-9_:-]+|\.[A-Za-z0-9_-]+|\[[^\]]+\])*)$"
)
_CSS_PRED_RE = re.compile(
    r"#([A-Za-z0-9_:-]+)|\.([A-Za-z0-9_-]+)|\[\s*([A-Za-z0-9_:-]+)\s*(?:=\s*(?:'([^']*)'|\"([^\"]*)\"|([^\]]*)))?\s*\]"  # noqa: E501
)


def _css_xpath_literal(value: str) -> str:
    if "'" not in value:
        return f"'{value}'"
    if '"' not in value:
        return f'"{value}"'
    parts = value.split("'")
    return "concat(" + ", \"'\", ".join(f"'{p}'" for p in parts) + ")"


def _css_selector_to_xpath(selector: str) -> str | None:
    """Convert a deterministic CSS selector (tag, #id, .class, [attr='val'], > / space) to XPath."""
    raw = selector.strip()
    if not raw:
        return None
    tokens = re.split(r"\s*(>)\s*|\s+", raw)
    parts: list[str] = []
    axis = ".//"
    for tok in tokens:
        if not tok:
            continue
        if tok == ">":
            axis = "./"
            continue
        m = _CSS_SEGMENT_RE.match(tok)
        if not m:
            return None
        tag = m.group("tag") or "*"
        preds_raw = m.group("preds") or ""
        conds: list[str] = []
        pos = 0
        for pm in _CSS_PRED_RE.finditer(preds_raw):
            if pm.start() != pos:
                return None
            pos = pm.end()
            el_id, cls, attr_name, sq_val, dq_val, uq_val = pm.groups()
            if el_id is not None:
                conds.append(f"@id={_css_xpath_literal(el_id)}")
            elif cls is not None:
                conds.append(
                    f"contains(concat(' ', normalize-space(@class), ' '), "
                    f"{_css_xpath_literal(' ' + cls + ' ')})"
                )
            elif attr_name is not None:
                val = (
                    sq_val
                    if sq_val is not None
                    else (dq_val if dq_val is not None else uq_val)
                )
                if val is None:
                    conds.append(f"@{attr_name}")
                else:
                    conds.append(f"@{attr_name}={_css_xpath_literal(val)}")
        if pos != len(preds_raw):
            return None
        step = f"{axis}{tag}"
        if conds:
            step += "[" + " and ".join(conds) + "]"
        parts.append(step)
        axis = "//"
    return "".join(parts) if parts else None


def _css_all_matches(html_text: str, selector: str, attribute: str = "") -> list[str]:
    """Evaluate a CSS selector against HTML text matching JMeter HtmlExtractor semantics."""
    if not html_text or not selector or "<" not in html_text:
        return []
    xpath = _css_selector_to_xpath(selector)
    if not xpath:
        return []
    try:
        doc = lxml_html.fromstring(html_text)
        nodes = doc.xpath(xpath)
    except Exception:
        return []
    out: list[str] = []
    attr = attribute.strip()
    for node in nodes:
        if attr:
            val = node.get(attr)
            if val is not None:
                out.append(str(val))
        else:
            txt = " ".join("".join(node.itertext()).split())
            if txt:
                out.append(txt)
    return out


def _css_extract(
    html_text: str, selector: str, attribute: str = "", match_number: int = 1
) -> str | None:
    matches = _css_all_matches(html_text, selector, attribute)
    if match_number <= 0 or match_number > len(matches):
        return None
    return matches[match_number - 1]


def _build_css_selector(
    html1: str,
    val1: str,
    html2: str,
    val2: str,
    *,
    input_name: str = "",
    attr_name: str = "",
) -> tuple[str, str, int] | None:
    """Build a deterministic `(css_selector, attribute, match_number)` for an HTML response."""
    if not html1 or "<" not in html1:
        return None
    try:
        doc1 = lxml_html.fromstring(html1)
    except Exception:
        return None

    candidates: list[tuple[str, str]] = []
    if input_name and attr_name and re.match(r"^[A-Za-z0-9_:-]+$", input_name):
        candidates.append((f"input[name='{input_name}']", attr_name))
        candidates.append((f"input#{input_name}", attr_name))
        candidates.append((f"[name='{input_name}']", attr_name))
        candidates.append((f"#{input_name}", attr_name))

    # Discover exact attribute or text matches directly in the parsed HTML tree
    for el in doc1.iter():
        tag = str(el.tag).lower()
        if not re.match(r"^[a-z0-9_-]+$", tag):
            continue
        el_id = el.get("id") or ""
        el_name = el.get("name") or ""
        for k, aval in el.attrib.items():
            if aval == val1 and k not in {"id", "name", "class", "style", "type"}:
                if el_name and re.match(r"^[A-Za-z0-9_:-]+$", el_name):
                    candidates.append((f"{tag}[name='{el_name}']", k))
                if el_id and re.match(r"^[A-Za-z0-9_:-]+$", el_id):
                    candidates.append((f"{tag}#{el_id}", k))
                if k.startswith("data-"):
                    candidates.append((f"{tag}[{k}]", k))
        if not attr_name or tag not in {"input", "meta"}:
            txt = " ".join("".join(el.itertext()).split())
            if txt == val1:
                if el_id and re.match(r"^[A-Za-z0-9_:-]+$", el_id):
                    candidates.append((f"#{el_id}", ""))
                elif el_name and re.match(r"^[A-Za-z0-9_:-]+$", el_name):
                    candidates.append((f"{tag}[name='{el_name}']", ""))
                else:
                    raw_cls = (el.get("class") or "").split()
                    cls_list = [c for c in raw_cls if re.match(r"^[A-Za-z0-9_-]+$", c)]
                    if cls_list:
                        candidates.append((f"{tag}.{cls_list[0]}", ""))

    seen: set[tuple[str, str]] = set()
    for expr, attr in candidates:
        key = (expr, attr)
        if key in seen:
            continue
        seen.add(key)
        m1 = _css_all_matches(html1, expr, attr)
        if val1 not in m1:
            continue
        m_num = m1.index(val1) + 1
        if html2 and html2 != html1:
            if _css_extract(html2, expr, attr, m_num) != val2:
                continue
        elif _css_extract(html1, expr, attr, m_num) != val1:
            continue
        return expr, attr, m_num
    return None


_GOOD_LEFT_ANCHORS = frozenset({'"', "'", "<", ">", "=", ":", ";", "&", "?", " ", "\n", "\t"})


def _build_boundary_pair(
    text1: str,
    val1: str,
    text2: str,
    val2: str,
    *,
    header_name: str = "",
    input_name: str = "",
) -> tuple[str, str, int] | None:
    """Build shortest clean `(left_boundary, right_boundary, match_number)` around `val1`."""
    if not text1 or not val1 or val1 not in text1:
        return None

    candidates: list[tuple[str, str]] = []
    if header_name:
        for line in text1.splitlines():
            if line.lower().startswith(header_name.lower() + ":") and val1 in line:
                idx = line.find(val1)
                left_full = line[:idx]
                right_full = line[idx + len(val1) :]
                if right_full:
                    rb = right_full[:1]
                    if rb not in val1:
                        for anchor_len in (min(len(left_full), 24), 16, 12, len(left_full)):
                            lb = left_full[-min(len(left_full), anchor_len) :]
                            if lb:
                                candidates.append((lb, rb))

    if input_name:
        candidates.extend(
            [
                (f"<{input_name}>", f"</{input_name}>"),
                (f'"{input_name}":"', '"'),
                (f'"{input_name}": "', '"'),
                (f"\\'{input_name}\\':\\'", "\\'"),
                (f'\\"{input_name}\\":\\"', '\\"'),
                (f"'{input_name}':'", "'"),
                (f"{input_name}=", "&"),
                (f"{input_name}=", '"'),
                (f"{input_name}=", "'"),
            ]
        )

    for lb, rb in candidates:
        m1 = _boundary_all_matches(text1, lb, rb)
        if val1 in m1:
            m_num = m1.index(val1) + 1
            if _boundary_extract(text2, lb, rb, m_num) == val2:
                return lb, rb, m_num

    # General boundary search preferring structural left delimiters
    search_start = 0
    while True:
        pos1 = text1.find(val1, search_start)
        if pos1 < 0:
            break
        search_start = pos1 + 1
        right_ch = text1[pos1 + len(val1) : pos1 + len(val1) + 1]
        if not right_ch or right_ch in val1:
            continue
        rb_options = [right_ch]
        for rlen in (2, 3, 4):
            r_cand = text1[pos1 + len(val1) : pos1 + len(val1) + rlen]
            if len(r_cand) == rlen and "\n" not in r_cand and r_cand not in val1:
                rb_options.append(r_cand)

        # Prefer natural structural boundary starts first
        left_offsets: list[int] = []
        for llen in range(3, min(48, pos1) + 1):
            start_pos = pos1 - llen
            if (
                start_pos == 0
                or text1[start_pos - 1] in _GOOD_LEFT_ANCHORS
                or text1[start_pos] in _GOOD_LEFT_ANCHORS
            ):
                left_offsets.append(llen)
        for llen in range(3, min(48, pos1) + 1):
            if llen not in left_offsets:
                left_offsets.append(llen)

        for llen in left_offsets:
            lb = text1[pos1 - llen : pos1]
            if "\r" in lb or "\n" in lb:
                continue
            for rb in rb_options:
                m1 = _boundary_all_matches(text1, lb, rb)
                if len(m1) > 25 or val1 not in m1:
                    continue
                m_num = m1.index(val1) + 1
                if _boundary_extract(text2, lb, rb, m_num) == val2:
                    return lb, rb, m_num
    return None


def count_extractor_matches(
    *,
    extractor_type: ExtractorType,
    expression: str,
    scope_target: str,
    source_req1: Request,
    source_req2: Request | None = None,
    css_attribute: str = "",
    left_boundary: str = "",
    right_boundary: str = "",
) -> tuple[int | None, int | None]:
    """Count total matches produced by an extractor in Run 1 and Run 2 source responses."""
    if extractor_type == ExtractorType.BOUNDARY:
        if not left_boundary or not right_boundary:
            return None, None
        t1_b = (
            _format_raw_headers(source_req1.response_headers)
            if scope_target == "headers"
            else source_req1.response_data
        )
        c1_b = len(_boundary_all_matches(t1_b, left_boundary, right_boundary))
        c2_b: int | None = None
        if source_req2 is not None:
            t2_b = (
                _format_raw_headers(source_req2.response_headers)
                if scope_target == "headers"
                else source_req2.response_data
            )
            c2_b = len(_boundary_all_matches(t2_b, left_boundary, right_boundary))
        return c1_b, c2_b

    if not expression:
        return None, None

    if extractor_type == ExtractorType.REGEX:
        t1 = (
            _format_raw_headers(source_req1.response_headers)
            if scope_target == "headers"
            else source_req1.response_data
        )
        c1 = len(_regex_all_matches(t1, expression))
        c2: int | None = None
        if source_req2 is not None:
            t2 = (
                _format_raw_headers(source_req2.response_headers)
                if scope_target == "headers"
                else source_req2.response_data
            )
            c2 = len(_regex_all_matches(t2, expression))
        return c1, c2

    if extractor_type == ExtractorType.CSS:
        c1_css = len(_css_all_matches(source_req1.response_data, expression, css_attribute))
        c2_css = (
            len(_css_all_matches(source_req2.response_data, expression, css_attribute))
            if source_req2 is not None
            else None
        )
        return c1_css, c2_css

    if extractor_type == ExtractorType.JSON:
        def _count_json(req: Request) -> int:
            try:
                parsed = json.loads(req.response_data)
            except json.JSONDecodeError:
                return 0
            return 1 if _eval_simple_jsonpath(parsed, expression) is not None else 0

        c1_j = _count_json(source_req1)
        c2_j = _count_json(source_req2) if source_req2 is not None else None
        return c1_j, c2_j

    return None, None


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
    css_attribute: str = "",
    left_boundary: str = "",
    right_boundary: str = "",
) -> bool:
    """Mandatory validation: expression must extract expected values from BOTH Run 1 and Run 2."""
    if extractor_type == ExtractorType.BOUNDARY:
        if not left_boundary or not right_boundary:
            return False
        t1_b = (
            _format_raw_headers(source_req1.response_headers)
            if scope_target == "headers"
            else source_req1.response_data
        )
        t2_b = (
            _format_raw_headers(source_req2.response_headers)
            if scope_target == "headers"
            else source_req2.response_data
        )
        return (
            _boundary_extract(t1_b, left_boundary, right_boundary, match_number) == expected_run1
            and _boundary_extract(t2_b, left_boundary, right_boundary, match_number)
            == expected_run2
        )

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

    if extractor_type == ExtractorType.CSS:
        got1_c = _css_extract(source_req1.response_data, expression, css_attribute, match_number)
        got2_c = _css_extract(source_req2.response_data, expression, css_attribute, match_number)
        return got1_c == expected_run1 and got2_c == expected_run2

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


_JSON_TOKEN_RE = re.compile(r'"(?:\\.|[^"\\])*"(?:\s*:)?')
_ALPHA_NUM_ONLY_RE = re.compile(r"^[A-Za-z0-9_]+$")


def _replace_in_json_text(text: str, variants: list[str], replacement: str) -> str:
    """Replace exact JSON scalar values in `text` without modifying JSON keys or partial words."""
    if not text:
        return text

    # Precompute escaped inner forms for string comparison
    target_set = set(variants)
    out_parts: list[str] = []
    last = 0

    for m in _JSON_TOKEN_RE.finditer(text):
        token = m.group(0)
        # Process unquoted scalar tokens in gap between string literals
        gap = text[last : m.start()]
        if gap:
            for v in variants:
                if v in gap:
                    gap = re.sub(
                        rf"(?<![A-Za-z0-9_.]){re.escape(v)}(?=\s*(?:[,\]\}}]|$))",
                        lambda _: replacement,
                        gap,
                    )
        out_parts.append(gap)

        if token.rstrip().endswith(":"):
            # JSON object key: never alter keys
            out_parts.append(token)
        else:
            try:
                decoded = json.loads(token)
            except json.JSONDecodeError:
                decoded = token[1:-1] if len(token) >= 2 else token
            if isinstance(decoded, str) and decoded in target_set:
                out_parts.append(f'"{replacement}"')
            else:
                out_parts.append(token)
        last = m.end()

    tail = text[last:]
    if tail:
        for v in variants:
            if v in tail:
                tail = re.sub(
                    rf"(?<![A-Za-z0-9_.]){re.escape(v)}(?=\s*(?:[,\]\}}]|$))",
                    lambda _: replacement,
                    tail,
                )
    out_parts.append(tail)
    return "".join(out_parts)


def _replace_in_scalar_or_text(
    text: str, variants: list[str], replacement: str, raw_val: str
) -> str:
    """Replace exact match or safe delimited substring in URL/query/form/header strings."""
    if text in variants:
        return replacement
    out = text
    is_short_word = bool(_ALPHA_NUM_ONLY_RE.match(raw_val)) and len(raw_val) < 8
    for v in variants:
        if v not in out:
            continue
        if is_short_word:
            # Avoid corrupting partial identifiers like "superadmin" or "/admin_panel"
            out = re.sub(
                rf"(?<![A-Za-z0-9_]){re.escape(v)}(?![A-Za-z0-9_])",
                lambda _: replacement,
                out,
            )
        else:
            out = out.replace(v, replacement)
    return out


def _replace_value_in_request(
    req: Request,
    raw_val: str,
    replacement: str,
    location_hint: ValueLocation | None = None,
    *,
    replace_path: bool = True,
) -> Request:
    """Replace literal `raw_val` (and URL-encoded form if needed) safely by field context."""
    if not raw_val:
        return req

    variants = [raw_val]
    q_val = quote(raw_val, safe="")
    qp_val = quote_plus(raw_val)
    for v in (q_val, qp_val):
        if v != raw_val and v not in variants:
            variants.append(v)

    is_body_hint = location_hint in {
        ValueLocation.BODY_JSON,
        ValueLocation.BODY_FORM,
        ValueLocation.BODY_RAW,
    }
    is_query_hint = location_hint == ValueLocation.QUERY
    is_header_hint = location_hint == ValueLocation.HEADER

    def _sub_path(text: str) -> str:
        if not replace_path or is_body_hint or is_query_hint or is_header_hint:
            return text
        if not text:
            return text
        segs = text.split("/")
        replaced = [
            replacement if s in variants else s
            for s in segs
        ]
        candidate = "/".join(replaced)
        if candidate != text:
            return candidate
        return _replace_in_scalar_or_text(text, variants, replacement, raw_val)

    def _sub_kv(val: str) -> str:
        if val in variants:
            return replacement
        return _replace_in_scalar_or_text(val, variants, replacement, raw_val)

    def _sub_raw(text: str) -> str:
        if not text:
            return text
        return _replace_in_scalar_or_text(text, variants, replacement, raw_val)

    new_path = _sub_path(req.path)
    new_query = (
        req.query_params
        if (is_body_hint or is_header_hint)
        else [(k, _sub_kv(v)) for k, v in req.query_params]
    )
    new_form = (
        req.form_params
        if (is_query_hint or is_header_hint)
        else [(k, _sub_kv(v)) for k, v in req.form_params]
    )
    new_headers = (
        req.request_headers
        if (is_body_hint or is_query_hint)
        else {k: _sub_raw(v) for k, v in req.request_headers.items()}
    )

    if req.body_type == BodyType.JSON and req.body:
        new_body = _replace_in_json_text(req.body, variants, replacement)
    elif req.body:
        new_body = _sub_raw(req.body)
    else:
        new_body = req.body

    new_raw_url = req.raw_url
    if req.raw_url and not is_body_hint and not is_header_hint:
        new_raw_url = _replace_in_scalar_or_text(req.raw_url, variants, replacement, raw_val)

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


def select_and_build_extractor(
    *,
    structure: str,
    scope_target: str,
    json_path: str,
    header_name: str,
    input_name: str,
    attr_name: str,
    src_r1: Request,
    src_r2: Request,
    expected_val1: str,
    expected_val2: str,
    prefer_css_and_boundary: bool = False,
) -> tuple[ExtractorType, str, int, str, str, str]:
    """Select and synthesize the best JMeter extractor for a confirmed server source.

    Returns `(extractor_type, expression, match_number, css_attr, left_bnd, right_bnd)`.
    """
    if structure == "json" and json_path:
        return ExtractorType.JSON, json_path, 1, "", "", ""

    if prefer_css_and_boundary and structure in {"html_input", "html_attr", "html_text"}:
        # URLs inside href/action/src need query-token extraction, not full attribute extraction
        is_query_inside_url_attr = (
            structure == "html_attr"
            and attr_name in {"href", "action", "src", "content"}
            and bool(input_name)
        )
        if not is_query_inside_url_attr:
            css_built = _build_css_selector(
                src_r1.response_data,
                expected_val1,
                src_r2.response_data,
                expected_val2,
                input_name=input_name,
                attr_name=attr_name,
            )
            if css_built is not None:
                expr, css_attr, m_num = css_built
                return ExtractorType.CSS, expr, m_num, css_attr, "", ""

    target1 = (
        _format_raw_headers(src_r1.response_headers)
        if scope_target == "headers"
        else src_r1.response_data
    )
    target2 = (
        _format_raw_headers(src_r2.response_headers)
        if scope_target == "headers"
        else src_r2.response_data
    )

    if prefer_css_and_boundary and structure in {"script_kv", "xml", "html_attr", "text"}:
        bnd_built = _build_boundary_pair(
            target1,
            expected_val1,
            target2,
            expected_val2,
            header_name=header_name,
            input_name=input_name,
        )
        if bnd_built is not None:
            lb, rb, m_num = bnd_built
            return ExtractorType.BOUNDARY, f"{lb}(...){rb}", m_num, "", lb, rb

    built = _build_shortest_unique_regex(
        target1,
        expected_val1,
        target2,
        expected_val2,
        header_name=header_name,
        input_name=input_name,
    )
    if built is not None:
        return ExtractorType.REGEX, built[0], built[1], "", "", ""

    if prefer_css_and_boundary:
        bnd_fallback = _build_boundary_pair(
            target1,
            expected_val1,
            target2,
            expected_val2,
            header_name=header_name,
            input_name=input_name,
        )
        if bnd_fallback is not None:
            lb, rb, m_num = bnd_fallback
            return ExtractorType.BOUNDARY, f"{lb}(...){rb}", m_num, "", lb, rb

    return ExtractorType.REGEX, "", 1, "", "", ""


def build_and_validate_correlations(
    sources: list[SourceCandidate],
    all_diffs: list[Diff],
    aligned_pairs: list[AlignmentPair],
    run1_requests: list[Request],
    diff_config: DiffConfig | None = None,
    *,
    prefer_css_and_boundary: bool = False,
) -> tuple[list[Correlation], list[Request]]:
    """Build validated extractors, create review items, and replace ${var} in later requests."""
    _ = diff_config or DiffConfig()
    pair_by_idx = {p.pair_index: p for p in aligned_pairs}

    # Group server sources that share the same (source_request_index, structure, path/anchor, val)
    grouped: dict[tuple[int, str, str, str], list[SourceCandidate]] = {}
    for cand in sources:
        anchor = (
            cand.json_path
            or cand.header_name
            or cand.input_name
            or cand.attr_name
            or cand.diff.field_name
        )
        key = (
            cand.source_request_index,
            cand.structure,
            anchor,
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

        raw_name_hint = (
            primary.json_path.rsplit(".", 1)[-1]
            if primary.json_path
            else (
                primary.input_name
                if primary.structure in {"html_input", "html_text", "xml", "script_kv"}
                and primary.input_name
                else primary.diff.field_name
            )
        )
        base_var = to_camel_var_name(raw_name_hint)
        var_name = _allocate_var_name(base_var, used_var_names)
        default_val = f"NOT_FOUND_{var_name}"

        (
            extractor_type,
            expression,
            match_number,
            css_attr,
            left_bnd,
            right_bnd,
        ) = select_and_build_extractor(
            structure=primary.structure,
            scope_target=primary.scope_target,
            json_path=primary.json_path,
            header_name=primary.header_name,
            input_name=primary.input_name,
            attr_name=primary.attr_name,
            src_r1=src_r1,
            src_r2=src_r2,
            expected_val1=primary.encoded_val1,
            expected_val2=primary.encoded_val2,
            prefer_css_and_boundary=prefer_css_and_boundary,
        )

        validated = validate_extractor(
            extractor_type=extractor_type,
            expression=expression,
            match_number=match_number,
            scope_target=primary.scope_target,
            source_req1=src_r1,
            source_req2=src_r2,
            expected_run1=primary.encoded_val1,
            expected_run2=primary.encoded_val2,
            css_attribute=css_attr,
            left_boundary=left_bnd,
            right_boundary=right_bnd,
        )
        mc1, mc2 = count_extractor_matches(
            extractor_type=extractor_type,
            expression=expression,
            scope_target=primary.scope_target,
            source_req1=src_r1,
            source_req2=src_r2,
            css_attribute=css_attr,
            left_boundary=left_bnd,
            right_boundary=right_bnd,
        )

        # Extractor must be placed BEFORE the first use
        usage_indices = sorted({c.diff.run1_request_index for c in cands})
        valid_order = all(primary.source_request_index < u for u in usage_indices)
        is_approved = (
            validated
            and valid_order
            and primary.confirmed_both_runs
            and primary.high_signal_static
        )

        status = CorrelationStatus.APPROVED if is_approved else CorrelationStatus.NEEDS_REVIEW
        reason = primary.diff.reason
        if not validated:
            reason = f"{reason} (Extractor validation failed across both runs; needs review.)"
        elif not valid_order:
            reason = f"{reason} (Source request is not strictly before usage; needs review.)"
        elif not primary.high_signal_static:
            reason = f"{reason} (Ambiguous same-value match; pre-built extractor ready to approve.)"

        corr = Correlation(
            id=f"corr_{idx}",
            var_name=var_name,
            correlation_type="correlation",
            source_request_index=primary.source_request_index,
            source_request_label=primary.source_request_label,
            extractor_type=extractor_type,
            expression=expression,
            css_attribute=css_attr,
            left_boundary=left_bnd,
            right_boundary=right_bnd,
            scope_all_subsamples=src_r1.is_redirect_chain,
            match_number=match_number,
            match_count_run1=mc1,
            match_count_run2=mc2,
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

    # Group CLIENT_GENERATED items by (var_base, expression, sample_run1) and auto-apply into JMX
    client_groups: dict[tuple[str, str, str], list[Diff]] = {}
    for diff in all_diffs:
        if diff.ignored:
            continue
        if diff.classification == DiffClassification.CLIENT_GENERATED:
            fn_expr = diff.suggested_function or ""
            base = to_camel_var_name(diff.field_name)
            client_groups.setdefault((base, fn_expr, diff.run1_value), []).append(diff)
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

    for (base, fn_expr, sample_val), cdiffs in client_groups.items():
        first_diff = cdiffs[0]
        var_name = _allocate_var_name(base, used_var_names)
        usage_indices = sorted({d.run1_request_index for d in cdiffs})
        has_expr = bool(fn_expr)
        correlations.append(
            Correlation(
                id=f"func_{first_diff.id}",
                var_name=var_name,
                correlation_type="function",
                source_request_index=None,
                source_request_label="",
                extractor_type=None,
                expression=fn_expr,
                sample_run1=sample_val,
                sample_run2=first_diff.run2_value,
                used_in_requests=usage_indices,
                confidence=0.90 if has_expr else 0.65,
                validated=has_expr,
                status=CorrelationStatus.APPROVED if has_expr else CorrelationStatus.NEEDS_REVIEW,
                reason=first_diff.reason,
                suggested_function=fn_expr or None,
            )
        )
        if has_expr:
            for d in cdiffs:
                u_idx = d.run1_request_index
                if 0 <= u_idx < len(updated_requests):
                    updated_requests[u_idx] = _replace_value_in_request(
                        updated_requests[u_idx],
                        d.run1_value,
                        fn_expr,
                        location_hint=d.location,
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
        css_attribute=corr.css_attribute,
        left_boundary=corr.left_boundary,
        right_boundary=corr.right_boundary,
    )
    mc1, mc2 = count_extractor_matches(
        extractor_type=corr.extractor_type,
        expression=corr.expression,
        scope_target=corr.scope_target,
        source_req1=run1_requests[idx],
        source_req2=run2_requests[idx],
        css_attribute=corr.css_attribute,
        left_boundary=corr.left_boundary,
        right_boundary=corr.right_boundary,
    )
    return corr.model_copy(
        update={
            "validated": ok,
            "match_count_run1": mc1,
            "match_count_run2": mc2,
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
