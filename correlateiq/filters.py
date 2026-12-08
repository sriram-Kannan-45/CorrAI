"""Step 2: Configurable filtering of static resources and third-party traffic."""

from __future__ import annotations

import fnmatch
import re
from pathlib import PurePosixPath
from urllib.parse import urlencode, urlsplit

from correlateiq.config import FilterConfig
from correlateiq.model import FilteredRequest, Request

_REGEX_HINT_RE = re.compile(r"(?:^\.\*|\\.|[\^$()+|{}])")


def _strip_outer_quotes(pat: str) -> str:
    s = pat.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in {'"', "'"}:
        return s[1:-1].strip()
    return s


def _normalize_host_pattern(pat: str) -> tuple[str, int | None]:
    """Return `(normalized_host_glob, optional_explicit_port)` from a host or URL pattern."""
    p = _strip_outer_quotes(pat).lower()
    if not p:
        return "", None
    explicit_port: int | None = None
    if "://" in p:
        parsed = urlsplit(p)
        p = parsed.hostname or p
        try:
            explicit_port = parsed.port
        except ValueError:
            explicit_port = None
    elif "/" in p:
        p = p.split("/", 1)[0]
    if ":" in p and not p.startswith("["):
        host_part, port_part = p.split(":", 1)
        p = host_part
        if port_part.isdigit():
            explicit_port = int(port_part)
    return p.strip(), explicit_port


def _match_host_globs(
    host: str, patterns: list[str], port: int | None = None, url: str = ""
) -> str | None:
    host_l = host.lower().strip()
    if not host_l:
        return None
    host_with_port = f"{host_l}:{port}" if port is not None else host_l
    for pat in patterns:
        clean_pat = _strip_outer_quotes(pat)
        if not clean_pat:
            continue
        if _REGEX_HINT_RE.search(clean_pat):
            try:
                rx = re.compile(clean_pat, re.IGNORECASE)
                target = url if ("://" in clean_pat or "/" in clean_pat) and url else host_with_port
                if rx.search(host_l) or rx.search(target):
                    return pat
                continue
            except re.error:
                pass
        pat_l, pat_port = _normalize_host_pattern(clean_pat)
        if not pat_l:
            continue
        if pat_port is not None and port is not None and pat_port != port:
            continue
        if fnmatch.fnmatchcase(host_l, pat_l):
            return pat
        # Support "*.example.com" matching bare "example.com"
        if pat_l.startswith("*.") and host_l == pat_l[2:]:
            return pat
        # Support plain domain "example.com" matching both "example.com" and "sub.example.com"
        if (
            not any(ch in pat_l for ch in "*?[")
            and (host_l == pat_l or host_l.endswith("." + pat_l))
        ):
            return pat
    return None


def _match_extension(path: str, extensions: list[str]) -> str | None:
    if not path or path.endswith("/"):
        return None
    clean_path = path.split("?", 1)[0].split("#", 1)[0].split(";", 1)[0].strip()
    if not clean_path or clean_path.endswith("/"):
        return None
    suffix = PurePosixPath(clean_path).suffix.lstrip(".").lower()
    if not suffix:
        return None
    ext_set = {e.strip().lstrip("*").lstrip(".").lower() for e in extensions if e.strip()}
    if suffix in ext_set:
        return suffix
    return None


def _match_content_type(content_type: str, patterns: list[str]) -> str | None:
    if not content_type:
        return None
    ct_l = content_type.split(";", 1)[0].strip().lower()
    for pat in patterns:
        pat_l = pat.strip().lower()
        if not pat_l:
            continue
        if fnmatch.fnmatchcase(ct_l, pat_l):
            return pat
    return None


def _compile_url_patterns(raw_patterns: list[str]) -> list[tuple[str, re.Pattern[str]]]:
    compiled: list[tuple[str, re.Pattern[str]]] = []
    for raw in raw_patterns:
        pat = raw.strip()
        if not pat:
            continue
        try:
            compiled.append((pat, re.compile(pat, re.IGNORECASE)))
        except re.error:
            # Allow simple wildcard strings (e.g. `*favicon*`) without crashing
            compiled.append((pat, re.compile(fnmatch.translate(pat), re.IGNORECASE)))
    return compiled


def _effective_url(req: Request) -> str:
    if req.raw_url:
        return req.raw_url
    path_q = f"{req.path}?{urlencode(req.query_params)}" if req.query_params else req.path
    if req.host:
        port_part = f":{req.port}" if req.port is not None else ""
        return f"{req.protocol}://{req.host}{port_part}{path_q}"
    return path_q


def evaluate_filter_rule(
    req: Request,
    config: FilterConfig,
    *,
    compiled_regexes: list[tuple[str, re.Pattern[str]]] | None = None,
    active_include_hosts: list[str] | None = None,
    excluded_methods: set[str] | None = None,
) -> tuple[str, str] | None:
    """Return `(rule, reason)` if `req` should be filtered out, or `None` if kept."""
    inc_hosts = (
        active_include_hosts
        if active_include_hosts is not None
        else [h for h in config.include_hosts if h.strip()]
    )
    exc_methods = (
        excluded_methods
        if excluded_methods is not None
        else {m.strip().upper() for m in config.exclude_methods if m.strip()}
    )
    regexes = (
        compiled_regexes
        if compiled_regexes is not None
        else _compile_url_patterns(config.exclude_url_regex)
    )

    target_url = _effective_url(req)
    if (
        inc_hosts
        and _match_host_globs(req.host, inc_hosts, port=req.port, url=target_url) is None
    ):
        return (
            "include_hosts",
            f"Host '{req.host}' is not in include_hosts allowlist.",
        )

    method_u = req.method.strip().upper()
    if exc_methods and method_u in exc_methods:
        return (
            f"exclude_methods:{method_u}",
            f"HTTP method '{method_u}' matched exclude_methods.",
        )

    matched_host = _match_host_globs(
        req.host, config.exclude_hosts, port=req.port, url=target_url
    )
    if matched_host is not None:
        return (
            f"exclude_hosts:{matched_host}",
            f"Host '{req.host}' matched third-party exclude rule '{matched_host}'.",
        )

    matched_ext = (
        _match_extension(req.path, config.exclude_extensions)
        or _match_extension(urlsplit(target_url).path, config.exclude_extensions)
    )
    if matched_ext is not None:
        return (
            f"exclude_extensions:.{matched_ext}",
            f"Path '{req.path}' has excluded static extension '.{matched_ext}'.",
        )

    for raw_rx, rx in regexes:
        if rx.search(target_url) or rx.search(req.path):
            return (
                f"exclude_url_regex:{raw_rx}",
                f"URL matched exclude_url_regex '{raw_rx}'.",
            )

    matched_ct = _match_content_type(req.response_content_type, config.exclude_content_types)
    if matched_ct is not None:
        return (
            f"exclude_content_types:{matched_ct}",
            f"Response Content-Type '{req.response_content_type}' matched '{matched_ct}'.",
        )

    return None


def filter_requests(
    requests: list[Request],
    config: FilterConfig,
    *,
    recompute_think_times: bool = True,
) -> tuple[list[Request], list[FilteredRequest]]:
    """Filter static/third-party requests and record each removal with its rule.

    Re-indexes kept requests sequentially (`0..N-1`) and optionally recalculates
    `think_time_ms` between kept requests so static asset fetches do not mask real
    user pause gaps.
    """
    kept: list[Request] = []
    removed: list[FilteredRequest] = []
    compiled_regexes = _compile_url_patterns(config.exclude_url_regex)
    active_include_hosts = [h for h in config.include_hosts if h.strip()]
    excluded_methods = {m.strip().upper() for m in config.exclude_methods if m.strip()}

    for req in requests:
        hit = evaluate_filter_rule(
            req,
            config,
            compiled_regexes=compiled_regexes,
            active_include_hosts=active_include_hosts,
            excluded_methods=excluded_methods,
        )
        if hit is not None:
            rule, reason = hit
            removed.append(FilteredRequest(request=req, rule=rule, reason=reason))
            continue

        kept.append(req)

    reindexed: list[Request] = []
    prev_end_ts: int | None = None
    for idx, req in enumerate(kept):
        think = req.think_time_ms
        if recompute_think_times:
            think = max(0, req.ts - prev_end_ts) if prev_end_ts is not None else 0
        reindexed.append(req.model_copy(update={"index": idx, "think_time_ms": think}))
        prev_end_ts = req.ts + req.elapsed_ms

    return reindexed, removed
