"""Deterministic synthetic JTL fixture generator for CorrelateIQ tests and demos."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape


@dataclass(frozen=True)
class SyntheticRunSpec:
    """Parameters describing one synthetic recording run."""

    username: str
    csrf_token: str
    order_id: str
    base_ts: int = 1_700_000_000_000
    host: str = "app.example.local"
    port: int = 8080


def _http_sample_xml(
    *,
    ts: int,
    t: int,
    lb: str,
    rc: str,
    rm: str,
    url: str,
    method: str,
    query_string: str,
    request_header: str,
    response_header: str,
    response_data: str,
    cookies: str = "",
    sampler_data: str = "",
    subresults_xml: str = "",
    include_response_data: bool = True,
    include_headers: bool = True,
) -> str:
    """Render one `<httpSample>` XML element matching JMeter JTL format."""
    parts = [
        f'  <httpSample t="{t}" it="0" lt="{max(1, t - 10)}" ct="12" ts="{ts}" '
        f's="true" lb="{escape(lb)}" rc="{escape(rc)}" rm="{escape(rm)}" '
        f'tn="Thread Group 1-1" dt="text" by="{len(response_data.encode("utf-8"))}" '
        f'sby="240" ng="1" na="1" hn="recorder">'
    ]
    if include_headers:
        parts.append(
            f'    <responseHeader class="java.lang.String">'
            f"{escape(response_header)}</responseHeader>"
        )
        parts.append(
            f'    <requestHeader class="java.lang.String">'
            f"{escape(request_header)}</requestHeader>"
        )
    if include_response_data:
        parts.append(
            f'    <responseData class="java.lang.String">'
            f"{escape(response_data)}</responseData>"
        )
    parts.append(f'    <cookies class="java.lang.String">{escape(cookies)}</cookies>')
    parts.append(f'    <method class="java.lang.String">{escape(method)}</method>')
    parts.append(
        f'    <queryString class="java.lang.String">{escape(query_string)}</queryString>'
    )
    parts.append(
        f'    <samplerData class="java.lang.String">{escape(sampler_data)}</samplerData>'
    )
    parts.append(f"    <java.net.URL>{escape(url)}</java.net.URL>")
    if subresults_xml:
        parts.append(subresults_xml)
    parts.append("  </httpSample>")
    return "\n".join(parts)


def _wrap_test_results(samples_xml: list[str]) -> str:
    body = "\n".join(samples_xml)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<testResults version="1.2">\n'
        f"{body}\n"
        "</testResults>\n"
    )


def build_standard_flow_jtl(
    spec: SyntheticRunSpec,
    *,
    include_response_data: bool = True,
    include_headers: bool = True,
) -> str:
    """Build a synthetic XML JTL string matching the CorrelateIQ acceptance scenario.

    Flow:
      1. GET /login (HTML with hidden input `csrf`, plus embedded CSS subresult)
      2. Standalone noise: GET /static/site.css, GET /static/app.js,
         GET /assets/logo.png, POST google-analytics
      3. POST /login (body: user=<username>&csrf=<csrf_token>)
      4. POST /api/order (after >3s think time, JSON response {"orderId": <order_id>})
      5. GET /api/order/<order_id> (JSON response)
    """
    base_url = f"http://{spec.host}:{spec.port}"
    common_req_headers = (
        f"Host: {spec.host}:{spec.port}\n"
        "Connection: keep-alive\n"
        "User-Agent: Mozilla/5.0\n"
        "X-App-Client: web-ui\n"
    )
    ts = spec.base_ts

    embedded_css = _http_sample_xml(
        ts=ts + 15,
        t=20,
        lb=f"{base_url}/static/login.css",
        rc="200",
        rm="OK",
        url=f"{base_url}/static/login.css",
        method="GET",
        query_string="",
        request_header=common_req_headers,
        response_header="HTTP/1.1 200 OK\nContent-Type: text/css\n",
        response_data="body { margin: 0; }",
        include_response_data=include_response_data,
        include_headers=include_headers,
    )

    login_html = (
        "<!DOCTYPE html><html><head><title>Login</title></head>"
        '<body><form method="POST" action="/login">'
        '<input type="text" name="user" value="" />'
        f'<input type="hidden" name="csrf" value="{spec.csrf_token}" />'
        '<button type="submit">Sign In</button></form></body></html>'
    )
    s1 = _http_sample_xml(
        ts=ts,
        t=120,
        lb="/login",
        rc="200",
        rm="OK",
        url=f"{base_url}/login",
        method="GET",
        query_string="",
        request_header=common_req_headers + "Accept: text/html\n",
        response_header=(
            "HTTP/1.1 200 OK\nContent-Type: text/html; charset=utf-8\n"
            f"Set-Cookie: JSESSIONID=sess_{spec.csrf_token}; Path=/\n"
        ),
        response_data=login_html,
        subresults_xml=embedded_css,
        include_response_data=include_response_data,
        include_headers=include_headers,
    )

    s_css = _http_sample_xml(
        ts=ts + 140,
        t=15,
        lb="/static/site.css",
        rc="200",
        rm="OK",
        url=f"{base_url}/static/site.css",
        method="GET",
        query_string="",
        request_header=common_req_headers,
        response_header="HTTP/1.1 200 OK\nContent-Type: text/css\n",
        response_data=".btn { color: #333; }",
        include_response_data=include_response_data,
        include_headers=include_headers,
    )
    s_js = _http_sample_xml(
        ts=ts + 160,
        t=25,
        lb="/static/app.js",
        rc="200",
        rm="OK",
        url=f"{base_url}/static/app.js",
        method="GET",
        query_string="",
        request_header=common_req_headers,
        response_header="HTTP/1.1 200 OK\nContent-Type: application/javascript\n",
        response_data="console.log('app');",
        include_response_data=include_response_data,
        include_headers=include_headers,
    )
    s_png = _http_sample_xml(
        ts=ts + 190,
        t=10,
        lb="/assets/logo.png",
        rc="200",
        rm="OK",
        url=f"{base_url}/assets/logo.png",
        method="GET",
        query_string="",
        request_header=common_req_headers,
        response_header="HTTP/1.1 200 OK\nContent-Type: image/png\n",
        response_data="PNGDATA",
        include_response_data=include_response_data,
        include_headers=include_headers,
    )
    s_ga = _http_sample_xml(
        ts=ts + 210,
        t=30,
        lb="https://www.google-analytics.com/g/collect",
        rc="204",
        rm="No Content",
        url="https://www.google-analytics.com/g/collect?v=2&tid=G-12345",
        method="POST",
        query_string="en=page_view",
        request_header="Host: www.google-analytics.com\nContent-Type: text/plain\n",
        response_header="HTTP/1.1 204 No Content\nContent-Type: text/plain\n",
        response_data="ok",
        sampler_data="en=page_view",
        include_response_data=include_response_data,
        include_headers=include_headers,
    )

    login_body = f"user={spec.username}&csrf={spec.csrf_token}"
    s2 = _http_sample_xml(
        ts=ts + 1400,
        t=90,
        lb="/login",
        rc="200",
        rm="OK",
        url=f"{base_url}/login",
        method="POST",
        query_string=login_body,
        request_header=(
            common_req_headers
            + "Content-Type: application/x-www-form-urlencoded\n"
            + f"Content-Length: {len(login_body)}\n"
            + f"Cookie: JSESSIONID=sess_{spec.csrf_token}\n"
        ),
        response_header="HTTP/1.1 200 OK\nContent-Type: application/json\n",
        response_data=f'{{"authenticated": true, "user": "{spec.username}"}}',
        sampler_data=f"POST {base_url}/login\n\nPOST data:\n{login_body}",
        include_response_data=include_response_data,
        include_headers=include_headers,
    )

    order_req_body = '{"item": "widget-pro", "qty": 1}'
    s3 = _http_sample_xml(
        ts=ts + 5500,
        t=110,
        lb="/api/order",
        rc="201",
        rm="Created",
        url=f"{base_url}/api/order",
        method="POST",
        query_string=order_req_body,
        request_header=(
            common_req_headers
            + "Content-Type: application/json\n"
            + f"Content-Length: {len(order_req_body)}\n"
            + f"Cookie: JSESSIONID=sess_{spec.csrf_token}\n"
        ),
        response_header="HTTP/1.1 201 Created\nContent-Type: application/json\n",
        response_data=f'{{"orderId": {spec.order_id}, "status": "created"}}',
        sampler_data=f"POST {base_url}/api/order\n\nPOST data:\n{order_req_body}",
        include_response_data=include_response_data,
        include_headers=include_headers,
    )

    s4 = _http_sample_xml(
        ts=ts + 6150,
        t=45,
        lb=f"/api/order/{spec.order_id}",
        rc="200",
        rm="OK",
        url=f"{base_url}/api/order/{spec.order_id}",
        method="GET",
        query_string="",
        request_header=(
            common_req_headers
            + "Accept: application/json\n"
            + f"Cookie: JSESSIONID=sess_{spec.csrf_token}\n"
        ),
        response_header="HTTP/1.1 200 OK\nContent-Type: application/json\n",
        response_data=(
            f'{{"orderId": {spec.order_id}, "user": "{spec.username}", "status": "created"}}'
        ),
        include_response_data=include_response_data,
        include_headers=include_headers,
    )

    return _wrap_test_results([s1, s_css, s_js, s_png, s_ga, s2, s3, s4])


def build_csv_jtl(spec: SyntheticRunSpec) -> str:
    """Build a synthetic CSV JTL string (missing bodies/headers)."""
    lines = [
        "timeStamp,elapsed,label,responseCode,responseMessage,threadName,dataType,success,bytes",
        f"{spec.base_ts},120,/login,200,OK,Thread Group 1-1,text,true,512",
        f"{spec.base_ts + 1400},90,/login,200,OK,Thread Group 1-1,text,true,128",
    ]
    return "\n".join(lines) + "\n"


def build_mismatched_flow_jtl(variant: int, base_ts: int = 1_700_000_000_000) -> str:
    """Build two deliberately mismatched JTL flows to trigger alignment confidence failure."""
    host = "http://app.example.local:8080"
    if variant == 1:
        specs = [
            ("GET", "/alpha", "", '{"ok":true}'),
            ("POST", "/beta", '{"x":"111111"}', '{"id":"111111"}'),
        ]
    else:
        specs = [
            ("DELETE", "/omega/99", "", '{"deleted":true}'),
            ("PUT", "/gamma/42", '{"y":"222222"}', '{"updated":true}'),
        ]

    samples = [
        _http_sample_xml(
            ts=base_ts + i * 500,
            t=40,
            lb=path,
            rc="200",
            rm="OK",
            url=f"{host}{path}",
            method=method,
            query_string=body,
            request_header="Host: app.example.local:8080\nContent-Type: application/json\n",
            response_header="HTTP/1.1 200 OK\nContent-Type: application/json\n",
            response_data=resp,
            sampler_data=body,
        )
        for i, (method, path, body, resp) in enumerate(specs)
    ]
    return _wrap_test_results(samples)


def build_multi_source_jtl(token: str, base_ts: int = 1_700_000_000_000) -> str:
    """Build a JTL where the same dynamic token appears in two earlier responses."""
    host = "http://app.example.local:8080"
    samples = [
        _http_sample_xml(
            ts=base_ts,
            t=30,
            lb="/seed",
            rc="200",
            rm="OK",
            url=f"{host}/seed",
            method="GET",
            query_string="",
            request_header="Host: app.example.local:8080\n",
            response_header="HTTP/1.1 200 OK\nContent-Type: application/json\n",
            response_data=f'{{"earlyToken": "{token}"}}',
        ),
        _http_sample_xml(
            ts=base_ts + 400,
            t=30,
            lb="/refresh",
            rc="200",
            rm="OK",
            url=f"{host}/refresh",
            method="GET",
            query_string="",
            request_header="Host: app.example.local:8080\n",
            response_header="HTTP/1.1 200 OK\nContent-Type: application/json\n",
            response_data=f'{{"freshToken": "{token}"}}',
        ),
        _http_sample_xml(
            ts=base_ts + 900,
            t=50,
            lb="/checkout",
            rc="200",
            rm="OK",
            url=f"{host}/checkout",
            method="POST",
            query_string=f'{{"token": "{token}"}}',
            request_header="Host: app.example.local:8080\nContent-Type: application/json\n",
            response_header="HTTP/1.1 200 OK\nContent-Type: application/json\n",
            response_data='{"done": true}',
            sampler_data=f'{{"token": "{token}"}}',
        ),
    ]
    return _wrap_test_results(samples)


def build_short_coincidental_jtl(tab_val: str, base_ts: int = 1_700_000_000_000) -> str:
    """Build a JTL with a short coincidental query parameter not present in earlier responses."""
    host = "http://app.example.local:8080"
    samples = [
        _http_sample_xml(
            ts=base_ts,
            t=30,
            lb="/home",
            rc="200",
            rm="OK",
            url=f"{host}/home",
            method="GET",
            query_string="",
            request_header="Host: app.example.local:8080\n",
            response_header="HTTP/1.1 200 OK\nContent-Type: text/html\n",
            response_data="<html><body>Home</body></html>",
        ),
        _http_sample_xml(
            ts=base_ts + 400,
            t=30,
            lb="/items",
            rc="200",
            rm="OK",
            url=f"{host}/items?tab={tab_val}",
            method="GET",
            query_string="",
            request_header="Host: app.example.local:8080\n",
            response_header="HTTP/1.1 200 OK\nContent-Type: application/json\n",
            response_data='{"items": []}',
        ),
    ]
    return _wrap_test_results(samples)


def generate_standard_fixtures(out_dir: str | Path) -> dict[str, Path]:
    """Write Run 1, Run 2, inputs.csv, and negative JTL fixtures into `out_dir`."""
    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)

    run1_spec = SyntheticRunSpec(username="alice", csrf_token="AB12", order_id="501")
    run2_spec = SyntheticRunSpec(
        username="bob", csrf_token="ZX99", order_id="777", base_ts=1_700_003_600_000
    )

    files: dict[str, tuple[str, str]] = {
        "run1": ("run1.xml", build_standard_flow_jtl(run1_spec)),
        "run2": ("run2.xml", build_standard_flow_jtl(run2_spec)),
        "inputs": (
            "inputs.csv",
            "field,run1_value,run2_value,where_used\nusername,alice,bob,POST /login\n",
        ),
        "negative_no_response_data": (
            "negative_no_response_data.xml",
            build_standard_flow_jtl(run1_spec, include_response_data=False),
        ),
        "negative_no_headers": (
            "negative_no_headers.xml",
            build_standard_flow_jtl(run1_spec, include_headers=False),
        ),
        "negative_csv": ("negative_csv.jtl", build_csv_jtl(run1_spec)),
        "mismatched_run1": ("mismatched_run1.xml", build_mismatched_flow_jtl(1)),
        "mismatched_run2": (
            "mismatched_run2.xml",
            build_mismatched_flow_jtl(2, base_ts=1_700_003_600_000),
        ),
        "multi_source_run1": ("multi_source_run1.xml", build_multi_source_jtl("tok_alpha_901")),
        "multi_source_run2": (
            "multi_source_run2.xml",
            build_multi_source_jtl("tok_beta_902", base_ts=1_700_003_600_000),
        ),
        "short_coincidental_run1": (
            "short_coincidental_run1.xml",
            build_short_coincidental_jtl("12"),
        ),
        "short_coincidental_run2": (
            "short_coincidental_run2.xml",
            build_short_coincidental_jtl("34", base_ts=1_700_003_600_000),
        ),
    }

    written: dict[str, Path] = {}
    for key, (filename, content) in files.items():
        path = target / filename
        path.write_text(content, encoding="utf-8")
        written[key] = path
    return written


if __name__ == "__main__":
    default_out = Path(__file__).resolve().parent / "generated"
    for name, p in generate_standard_fixtures(default_out).items():
        print(f"{name}: {p}")
