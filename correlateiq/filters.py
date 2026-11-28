"""Step 2: Configurable filtering of static resources and third-party traffic."""

from __future__ import annotations

import fnmatch
import re
from pathlib import PurePosixPath

from correlateiq.config import FilterConfig
from correlateiq.model import FilteredRequest, Request


def _match_host_globs(host: str, patterns: list[str]) -> str | None:
    host_l = host.lower().strip()
    for pat in patterns:
        pat_l = pat.lower().strip()
        if fnmatch.fnmatchcase(host_l, pat_l):
            return pat
        # Support "*.example.com" matching bare "example.com" or "sub.example.com"
        if pat_l.startswith("*.") and host_l == pat_l[2:]:
            return pat
    return None


def _match_extension(path: str, extensions: list[str]) -> str | None:
    if not path or path.endswith("/"):
        return None
    suffix = PurePosixPath(path).suffix.lstrip(".").lower()
    if not suffix:
        return None
    ext_set = {e.lstrip(".").lower() for e in extensions}
    if suffix in ext_set:
        return suffix
    return None


def _match_content_type(content_type: str, patterns: list[str]) -> str | None:
    if not content_type:
        return None
    ct_l = content_type.split(";", 1)[0].strip().lower()
    for pat in patterns:
        if fnmatch.fnmatchcase(ct_l, pat.strip().lower()):
            return pat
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
    compiled_regexes = [re.compile(rx, re.IGNORECASE) for rx in config.exclude_url_regex]

    for req in requests:
        if config.include_hosts and _match_host_globs(req.host, config.include_hosts) is None:
            removed.append(
                FilteredRequest(
                    request=req,
                    rule="include_hosts",
                    reason=f"Host '{req.host}' is not in include_hosts allowlist.",
                )
            )
            continue

        matched_host = _match_host_globs(req.host, config.exclude_hosts)
        if matched_host is not None:
            removed.append(
                FilteredRequest(
                    request=req,
                    rule=f"exclude_hosts:{matched_host}",
                    reason=f"Host '{req.host}' matched third-party exclude rule '{matched_host}'.",
                )
            )
            continue

        matched_ext = _match_extension(req.path, config.exclude_extensions)
        if matched_ext is not None:
            removed.append(
                FilteredRequest(
                    request=req,
                    rule=f"exclude_extensions:.{matched_ext}",
                    reason=f"Path '{req.path}' has excluded static extension '.{matched_ext}'.",
                )
            )
            continue

        matched_rx: str | None = None
        for raw_rx, rx in zip(config.exclude_url_regex, compiled_regexes, strict=True):
            if rx.search(req.raw_url or req.path):
                matched_rx = raw_rx
                break
        if matched_rx is not None:
            removed.append(
                FilteredRequest(
                    request=req,
                    rule=f"exclude_url_regex:{matched_rx}",
                    reason=f"URL matched exclude_url_regex '{matched_rx}'.",
                )
            )
            continue

        matched_ct = _match_content_type(req.response_content_type, config.exclude_content_types)
        if matched_ct is not None:
            removed.append(
                FilteredRequest(
                    request=req,
                    rule=f"exclude_content_types:{matched_ct}",
                    reason=(
                        f"Response Content-Type '{req.response_content_type}' matched "
                        f"'{matched_ct}'."
                    ),
                )
            )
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
