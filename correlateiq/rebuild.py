"""Step 1: Rebuild normalized HTTP requests from parsed top-level JTL samples."""

from __future__ import annotations

import json
import re
from urllib.parse import parse_qsl, urljoin, urlsplit

from correlateiq.model import BodyType, Request, Sample

MANAGED_HEADERS = frozenset(
    {
        "cookie",
        "content-length",
        "host",
        "connection",
        "proxy-connection",
        "transfer-encoding",
        "if-none-match",
        "if-modified-since",
    }
)

REDIRECT_STATUS_CODES = frozenset({"301", "302", "303", "307", "308"})
_STATIC_SUBRESULT_EXTS = frozenset(
    {
        "css",
        "js",
        "mjs",
        "png",
        "jpg",
        "jpeg",
        "gif",
        "svg",
        "ico",
        "woff",
        "woff2",
        "ttf",
        "eot",
        "otf",
        "map",
        "webp",
    }
)


def parse_raw_headers(raw: str) -> dict[str, str]:
    """Parse raw HTTP header lines into an ordered header dictionary.

    Skips HTTP status lines (e.g. `HTTP/1.1 200 OK`) and combines duplicate
    headers (such as multiple `Set-Cookie` lines) with newlines.
    """
    headers: dict[str, str] = {}
    if not raw:
        return headers

    existing_lower: dict[str, str] = {}
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.upper().startswith("HTTP/"):
            continue
        if ":" not in stripped:
            continue
        name, value = stripped.split(":", 1)
        name = name.strip()
        value = value.strip()
        if not name:
            continue
        key_lower = name.lower()
        if key_lower in existing_lower:
            orig_key = existing_lower[key_lower]
            headers[orig_key] = f"{headers[orig_key]}\n{value}"
        else:
            existing_lower[key_lower] = name
            headers[name] = value
    return headers


def _get_header_ci(headers: dict[str, str], target: str) -> str:
    target_lower = target.lower()
    for k, v in headers.items():
        if k.lower() == target_lower:
            return v
    return ""


def _strip_managed_headers(headers: dict[str, str]) -> dict[str, str]:
    return {k: v for k, v in headers.items() if k.lower() not in MANAGED_HEADERS}


def parse_cookie_header(raw_cookie: str) -> list[tuple[str, str]]:
    """Parse HTTP `Cookie` request header pairs into `(name, value)` tuples."""
    if not raw_cookie:
        return []
    pairs: list[tuple[str, str]] = []
    for part in raw_cookie.split(";"):
        item = part.strip()
        if not item or "=" not in item:
            continue
        name, val = item.split("=", 1)
        name = name.strip()
        val = val.strip()
        if name:
            pairs.append((name, val))
    return pairs


def _extract_content_type(headers: dict[str, str]) -> str:
    raw_ct = _get_header_ci(headers, "Content-Type")
    if not raw_ct:
        return ""
    return raw_ct.split(";", 1)[0].strip().lower()


def _infer_method(sample: Sample) -> str:
    if sample.method.strip():
        return sample.method.strip().upper()
    first_line = sample.sampler_data.strip().splitlines()[0] if sample.sampler_data.strip() else ""
    token = first_line.split(" ", 1)[0].strip().upper()
    if token in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}:
        return token
    return "GET"


def _strip_jmeter_sampler_footer(raw_body: str) -> str:
    """Strip trailing `[no cookies]` / `Cookie Data:` blocks appended by JMeter `<samplerData>`."""
    cleaned = re.split(r"\r?\n\s*(?:\[no cookies\]|Cookie Data:\s*\r?\n)", raw_body, maxsplit=1)[
        0
    ]
    return cleaned.rstrip("\r\n")


def _extract_body_and_type(
    sample: Sample, method: str, parsed_query: str, req_headers: dict[str, str]
) -> tuple[str, BodyType, list[tuple[str, str]]]:
    raw_body = sample.query_string
    if method in {"GET", "HEAD", "OPTIONS"} and raw_body == parsed_query:
        raw_body = ""
    if not raw_body and method in {"POST", "PUT", "PATCH", "DELETE"} and sample.sampler_data:
        marker = re.search(
            r"(?:POST|PUT|PATCH|DELETE)\s+data:\s*\r?\n(.*)$", sample.sampler_data, re.S
        )
        if marker:
            raw_body = _strip_jmeter_sampler_footer(marker.group(1))
    elif raw_body and ("\n[no cookies]" in raw_body or "\nCookie Data:" in raw_body):
        raw_body = _strip_jmeter_sampler_footer(raw_body)

    if not raw_body:
        return "", BodyType.NONE, []

    req_ct = _extract_content_type(req_headers)
    stripped = raw_body.strip()

    if "application/json" in req_ct or req_ct.endswith("+json"):
        return stripped, BodyType.JSON, []
    if "application/x-www-form-urlencoded" in req_ct:
        return raw_body, BodyType.FORM_URLENCODED, parse_qsl(raw_body, keep_blank_values=True)
    if "multipart/form-data" in req_ct:
        return raw_body, BodyType.MULTIPART, []
    if "xml" in req_ct:
        return raw_body, BodyType.XML, []

    # Heuristic fallback when Content-Type is omitted or text/plain
    if stripped.startswith(("{", "[")):
        try:
            json.loads(stripped)
            return stripped, BodyType.JSON, []
        except json.JSONDecodeError:
            pass
    if stripped.startswith("<"):
        return raw_body, BodyType.XML, []
    if "=" in raw_body and "\n" not in raw_body and " " not in raw_body:
        parsed_form = parse_qsl(raw_body, keep_blank_values=True)
        if parsed_form:
            return raw_body, BodyType.FORM_URLENCODED, parsed_form

    return raw_body, BodyType.RAW, []


def _is_embedded_static_subresult(sub: Sample) -> bool:
    if sub.rc in REDIRECT_STATUS_CODES:
        return False
    path = urlsplit(sub.url).path.lower()
    if "." in path.rsplit("/", 1)[-1]:
        ext = path.rsplit(".", 1)[-1]
        if ext in _STATIC_SUBRESULT_EXTS:
            return True
    resp_headers = parse_raw_headers(sub.response_header_raw)
    ct = _extract_content_type(resp_headers)
    return ct.startswith(("image/", "font/")) or ct in {
        "text/css",
        "application/javascript",
        "text/javascript",
    }


def _merge_response_headers(first_raw: str, final_raw: str) -> dict[str, str]:
    first_h = parse_raw_headers(first_raw)
    final_h = parse_raw_headers(final_raw)
    merged = dict(final_h)
    # Preserve Location and Set-Cookie from initial redirect hop if absent in final
    for key in ("Location", "Set-Cookie"):
        val = _get_header_ci(first_h, key)
        if val and not _get_header_ci(merged, key):
            merged[key] = val
        elif val and key == "Set-Cookie":
            existing = _get_header_ci(merged, "Set-Cookie")
            if val not in existing:
                for k in list(merged):
                    if k.lower() == "set-cookie":
                        merged[k] = f"{val}\n{existing}"
                        break
    return merged


def _build_single_request(
    sample: Sample,
    *,
    run_id: int,
    index: int,
    think_time_ms: int,
    final_hop: Sample | None = None,
    redirect_count: int = 0,
) -> Request:
    method = _infer_method(sample)
    parsed = urlsplit(sample.url)
    protocol = parsed.scheme.lower() or "http"
    host = parsed.hostname or sample.hostname or ""
    port = parsed.port
    path = parsed.path or "/"
    query_params = parse_qsl(parsed.query, keep_blank_values=True)

    raw_req_headers = parse_raw_headers(sample.request_header_raw)
    cookie_header_val = _get_header_ci(raw_req_headers, "Cookie") or sample.cookies
    cookies_kv = parse_cookie_header(cookie_header_val)
    req_headers = _strip_managed_headers(raw_req_headers)
    body, body_type, form_params = _extract_body_and_type(
        sample, method, parsed.query, raw_req_headers
    )

    if final_hop is not None:
        resp_headers = _merge_response_headers(
            sample.response_header_raw, final_hop.response_header_raw
        )
        response_data = final_hop.response_data or sample.response_data
        status_code = final_hop.rc or sample.rc
        response_message = final_hop.rm or sample.rm
    else:
        resp_headers = parse_raw_headers(sample.response_header_raw)
        response_data = sample.response_data
        status_code = sample.rc
        response_message = sample.rm

    resp_ct = _extract_content_type(resp_headers)

    return Request(
        index=index,
        run_id=run_id,
        label=sample.label or path,
        method=method,
        protocol=protocol,
        host=host,
        port=port,
        path=path,
        query_params=query_params,
        body=body,
        body_type=body_type,
        form_params=form_params,
        cookies_kv=cookies_kv,
        request_headers=req_headers,
        response_headers=resp_headers,
        response_content_type=resp_ct,
        response_data=response_data,
        status_code=status_code,
        response_message=response_message,
        ts=sample.ts,
        elapsed_ms=sample.t,
        think_time_ms=think_time_ms,
        is_redirect_chain=redirect_count > 0,
        redirect_count=redirect_count,
        raw_url=sample.url,
    )


def _infer_url(sample: Sample) -> str:
    """Resolve sample URL from `<java.net.URL>`, `<samplerData>`, or `Host` + label path."""
    raw = sample.url.strip()
    if raw:
        return raw
    first_line = (
        sample.sampler_data.strip().splitlines()[0].strip()
        if sample.sampler_data.strip()
        else ""
    )
    parts = first_line.split()
    if len(parts) >= 2 and parts[1].startswith(("http://", "https://")):
        return parts[1]
    if sample.label.startswith("/"):
        headers = parse_raw_headers(sample.request_header_raw)
        host_hdr = _get_header_ci(headers, "Host") or sample.hostname
        if host_hdr:
            scheme = "https" if host_hdr.endswith(":443") else "http"
            return f"{scheme}://{host_hdr}{sample.label}"
    return ""


def build_request_from_sample(
    sample: Sample,
    *,
    run_id: int = 1,
    index: int = 0,
    think_time_ms: int = 0,
) -> Request | None:
    """Normalize a single live or parsed `Sample` into a `Request` (collapsing nested redirects)."""
    inferred_url = _infer_url(sample)
    if not inferred_url:
        return None
    norm_sample = (
        sample
        if sample.url.strip() == inferred_url
        else sample.model_copy(update={"url": inferred_url})
    )
    non_static_subs = [s for s in norm_sample.subresults if not _is_embedded_static_subresult(s)]
    redirect_subs = [s for s in non_static_subs if s.rc in REDIRECT_STATUS_CODES]
    if norm_sample.rc in REDIRECT_STATUS_CODES or redirect_subs:
        last_hop: Sample = non_static_subs[-1] if non_static_subs else norm_sample
        redirect_count = len(redirect_subs) + (
            1 if norm_sample.rc in REDIRECT_STATUS_CODES else 0
        )
        return _build_single_request(
            norm_sample,
            run_id=run_id,
            index=index,
            think_time_ms=think_time_ms,
            final_hop=last_hop if last_hop is not norm_sample else None,
            redirect_count=max(1, redirect_count),
        )
    return _build_single_request(
        norm_sample,
        run_id=run_id,
        index=index,
        think_time_ms=think_time_ms,
    )


def _flatten_http_samples(samples: list[Sample]) -> list[Sample]:
    """Unwrap parent `<sample>` containers (e.g. Transaction Controllers) into HTTP samples."""
    out: list[Sample] = []
    for sample in samples:
        url = _infer_url(sample)
        if url:
            if sample.url.strip() == url:
                out.append(sample)
            else:
                out.append(sample.model_copy(update={"url": url}))
        elif sample.subresults:
            out.extend(_flatten_http_samples(sample.subresults))
    return out


def rebuild_requests(samples: list[Sample], run_id: int = 1) -> list[Request]:
    """Rebuild normalized HTTP/HTTPS requests from JTL samples.

    - Unwraps parent Transaction Controller `<sample>` containers whose children hold URLs.
    - Drops embedded-resource sub-results.
    - Collapses redirect chains (both nested subresult hops and consecutive
      top-level 3xx->GET hops) into the initial request so JMeter Follow Redirects
      handles the chain.
    - Computes think time as `max(0, this.ts - (prev.ts + prev.t))`.
    - Strips JMeter-managed headers (`Cookie`, `Content-Length`, `Host`, `Connection`).
    """
    flat_samples = _flatten_http_samples(samples)
    requests: list[Request] = []
    i = 0
    prev_end_ts: int | None = None

    while i < len(flat_samples):
        sample = flat_samples[i]
        # Skip non-HTTP recorder artifacts (e.g. JMeter CONNECT <sample> entries with no URL)
        if not sample.url.strip():
            i += 1
            continue
        think_time = max(0, sample.ts - prev_end_ts) if prev_end_ts is not None else 0

        # Check nested redirect subresults first
        non_static_subs = [s for s in sample.subresults if not _is_embedded_static_subresult(s)]
        redirect_subs = [s for s in non_static_subs if s.rc in REDIRECT_STATUS_CODES]
        if sample.rc in REDIRECT_STATUS_CODES or redirect_subs:
            # Also check if subsequent top-level samples continue the redirect chain
            chain_end_idx = i
            last_hop: Sample = non_static_subs[-1] if non_static_subs else sample
            redirect_count = len(redirect_subs) + (1 if sample.rc in REDIRECT_STATUS_CODES else 0)

            while chain_end_idx + 1 < len(flat_samples):
                cur_resp_h = parse_raw_headers(last_hop.response_header_raw)
                location = _get_header_ci(cur_resp_h, "Location")
                if not location or last_hop.rc not in REDIRECT_STATUS_CODES:
                    break
                nxt = flat_samples[chain_end_idx + 1]
                expected_url = urljoin(last_hop.url or sample.url, location)
                if _infer_method(nxt) == "GET" and nxt.url == expected_url:
                    chain_end_idx += 1
                    last_hop = nxt
                    redirect_count += 1
                else:
                    break

            req = _build_single_request(
                sample,
                run_id=run_id,
                index=len(requests),
                think_time_ms=think_time,
                final_hop=last_hop if last_hop is not sample else None,
                redirect_count=max(1, redirect_count),
            )
            requests.append(req)
            tail_sample = flat_samples[chain_end_idx]
            prev_end_ts = tail_sample.ts + tail_sample.t
            i = chain_end_idx + 1
            continue

        req = _build_single_request(
            sample,
            run_id=run_id,
            index=len(requests),
            think_time_ms=think_time,
        )
        requests.append(req)
        prev_end_ts = sample.ts + sample.t
        i += 1

    return requests


def extract_common_defaults(
    requests: list[Request],
    app_host_override: str | None = None,
) -> tuple[dict[str, str], str | None, str | None, int | None, list[Request]]:
    """Extract constant protocol/host/port and shared identical headers across requests.

    Returns `(common_headers, default_protocol, default_host, default_port, updated_requests)`
    where headers identical across every request are removed from per-request headers and
    placed into `common_headers` for a single HTTP Header Manager.
    """
    if not requests:
        return {}, None, app_host_override, None, []

    # Common headers identical across ALL requests
    first_headers = requests[0].request_headers
    common_headers: dict[str, str] = {}
    for key, val in first_headers.items():
        if all(
            _get_header_ci(req.request_headers, key) == val
            for req in requests[1:]
        ):
            common_headers[key] = val

    common_lower = {k.lower() for k in common_headers}
    updated: list[Request] = []
    for req in requests:
        remaining = {
            k: v for k, v in req.request_headers.items() if k.lower() not in common_lower
        }
        updated.append(req.model_copy(update={"request_headers": remaining}))

    default_proto: str | None
    default_host: str | None
    default_port: int | None
    if app_host_override:
        parsed_override = urlsplit(
            app_host_override if "://" in app_host_override else f"https://{app_host_override}"
        )
        default_proto = parsed_override.scheme or "https"
        default_host = parsed_override.hostname or app_host_override
        default_port = parsed_override.port
        return common_headers, default_proto, default_host, default_port, updated

    protos = {r.protocol for r in updated}
    hosts = {r.host for r in updated}
    ports = {r.port for r in updated}

    if len(hosts) == 1 and len(protos) == 1 and len(ports) == 1:
        default_proto = next(iter(protos))
        default_host = next(iter(hosts))
        default_port = next(iter(ports))
    else:
        # Select the dominant (protocol, host, port) tuple so secondary third-party/API
        # endpoints do not prevent dp_protocol/dp_host/dp_port defaults from being populated.
        counts: dict[tuple[str, str, int | None], int] = {}
        for r in updated:
            if not r.host:
                continue
            host_key = (r.protocol, r.host, r.port)
            counts[host_key] = counts.get(host_key, 0) + 1
        if counts:
            default_proto, default_host, default_port = max(counts, key=lambda k: counts[k])
        else:
            default_proto = next(iter(protos)) if len(protos) == 1 else None
            default_host = next(iter(hosts)) if len(hosts) == 1 else None
            default_port = next(iter(ports)) if len(ports) == 1 else None

    return common_headers, default_proto, default_host, default_port, updated
