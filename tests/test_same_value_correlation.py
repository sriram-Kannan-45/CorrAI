"""End-to-end tests for same-value / daily-rotating / single-run correlation detection."""

from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

from fastapi.testclient import TestClient
from lxml import etree
from typer.testing import CliRunner

from api.main import create_app
from correlateiq.cli import app as cli_app
from correlateiq.config import CorrelateConfig, FilterConfig
from correlateiq.filters import filter_requests
from correlateiq.model import BodyType, CorrelationStatus, Request
from correlateiq.pipeline import run_pipeline
from fixtures.generator import _http_sample_xml, _wrap_test_results
from tests.test_api import _wait_for_job


def _build_comprehensive_same_day_jtl(ts_offset: int = 0) -> str:
    """Build a realistic same-day recording exercising every dynamic source & usage slot."""
    ts = 1_796_000_000_000 + ts_offset
    host = "http://app.example.local:8080"
    base_hdr = "Host: app.example.local:8080\nUser-Agent: Mozilla/5.0\n"

    # 0. GET /boot: HTML with hidden CSRF, inline <script> config, link query param, and Set-Cookie
    boot_html = (
        "<!DOCTYPE html><html><head><title>Portal</title>"
        '<script>window.__BOOT__={"apiNonce":"NONCE_9988AA"};</script>'
        "</head><body>"
        '<form method="POST" action="/login">'
        '<input type="hidden" name="csrf" value="DAILY_CSRF_91" />'
        "</form>"
        '<a href="/sso?linkTok=LINK_776655">SSO</a>'
        "</body></html>"
    )
    s0 = _http_sample_xml(
        ts=ts,
        t=60,
        lb="/boot",
        rc="200",
        rm="OK",
        url=f"{host}/boot",
        method="GET",
        query_string="",
        request_header=base_hdr + "Accept: text/html\n",
        response_header=(
            "HTTP/1.1 200 OK\nContent-Type: text/html\n"
            "Set-Cookie: XSRF-TOKEN=DAILY_XSRF_77; Path=/\n"
        ),
        response_data=boot_html,
    )

    # 1. POST /login: sends form csrf + X-XSRF-TOKEN header; returns JWT + Location redirect ticket
    jwt_val = "eyJhbGciOiJIUzI1NiJ9.dailyPayload123.sigXYZ99"
    s1 = _http_sample_xml(
        ts=ts + 1500,
        t=70,
        lb="/login",
        rc="302",
        rm="Found",
        url=f"{host}/login?linkTok=LINK_776655",
        method="POST",
        query_string="user=alice&csrf=DAILY_CSRF_91",
        request_header=(
            base_hdr
            + "Content-Type: application/x-www-form-urlencoded\n"
            + "X-XSRF-TOKEN: DAILY_XSRF_77\n"
        ),
        response_header=(
            "HTTP/1.1 302 Found\n"
            "Content-Type: application/json\n"
            "Location: https://app.example.local:8080/cb?ticket=TK_DAILY_55\n"
        ),
        response_data=(
            f'{{"access_token":"{jwt_val}","businessDate":"2026-11-30","plan":"enterprise"}}'
        ),
        sampler_data="POST /login\n\nPOST data:\nuser=alice&csrf=DAILY_CSRF_91",
    )

    # 2. POST /api/order: sends Authorization: Bearer <jwt>, ticket query, nonce + static item JSON
    order_body = (
        '{"nonce":"NONCE_9988AA","item":"widget-pro","qty":1,'
        '"businessDate":"2026-11-30","reportDate":"2026-12-01","dob":"1992-05-14","plan":"enterprise"}'
    )
    s2 = _http_sample_xml(
        ts=ts + 5500,
        t=80,
        lb="/api/order",
        rc="201",
        rm="Created",
        url=f"{host}/api/order?ticket=TK_DAILY_55",
        method="POST",
        query_string=order_body,
        request_header=(
            base_hdr
            + "Content-Type: application/json\n"
            + f"Authorization: Bearer {jwt_val}\n"
        ),
        response_header="HTTP/1.1 201 Created\nContent-Type: application/json\n",
        response_data='{"orderId":501,"status":"created"}',
        sampler_data=f"POST /api/order\n\nPOST data:\n{order_body}",
    )

    # 3. GET /api/order/501: uses path orderId 501 and Authorization: Bearer <jwt>
    s3 = _http_sample_xml(
        ts=ts + 6100,
        t=35,
        lb="/api/order/501",
        rc="200",
        rm="OK",
        url=f"{host}/api/order/501",
        method="GET",
        query_string="",
        request_header=base_hdr + f"Authorization: Bearer {jwt_val}\n",
        response_header="HTTP/1.1 200 OK\nContent-Type: application/json\n",
        response_data='{"orderId":501,"status":"created"}',
    )

    # 4. POST /soap/auth -> returns XML SessionKey; 5. POST /soap/submit -> uses XML SessionKey
    s4 = _http_sample_xml(
        ts=ts + 6600,
        t=40,
        lb="/soap/auth",
        rc="200",
        rm="OK",
        url=f"{host}/soap/auth",
        method="POST",
        query_string="<AuthReq><App>portal</App></AuthReq>",
        request_header=base_hdr + "Content-Type: application/xml\n",
        response_header="HTTP/1.1 200 OK\nContent-Type: application/xml\n",
        response_data="<AuthResp><SessionKey>SOAP_SESS_44</SessionKey></AuthResp>",
    )
    s5 = _http_sample_xml(
        ts=ts + 7100,
        t=45,
        lb="/soap/submit",
        rc="200",
        rm="OK",
        url=f"{host}/soap/submit",
        method="POST",
        query_string="<SubmitReq><SessionKey>SOAP_SESS_44</SessionKey></SubmitReq>",
        request_header=base_hdr + "Content-Type: application/xml\n",
        response_header="HTTP/1.1 200 OK\nContent-Type: application/xml\n",
        response_data="<SubmitResp><Done>true</Done></SubmitResp>",
    )

    return _wrap_test_results([s0, s1, s2, s3, s4, s5])


def test_same_day_identical_runs_correlate_all_token_types(tmp_path: Path) -> None:
    r1 = tmp_path / "same_day_1.xml"
    r2 = tmp_path / "same_day_2.xml"
    r1.write_text(_build_comprehensive_same_day_jtl(0), encoding="utf-8")
    r2.write_text(_build_comprehensive_same_day_jtl(600_000), encoding="utf-8")

    result = run_pipeline(r1, r2, auto_inputs=True)
    approved = {
        c.var_name: c for c in result.correlations if c.status == CorrelationStatus.APPROVED
    }
    review = {
        c.var_name: c for c in result.correlations if c.status == CorrelationStatus.NEEDS_REVIEW
    }

    # All server-sourced high-signal tokens must be auto-approved & validated
    assert "dc_csrf_token" in approved
    assert "dc_link_tok" in approved
    assert "dc_x_xsrf_token" in approved
    assert "dc_ticket" in approved
    assert "dc_access_token" in approved
    assert "dc_business_date" in approved
    assert "dc_api_nonce" in approved
    assert "dc_order_id" in approved
    assert "dc_session_key" in approved

    for corr in approved.values():
        assert corr.validated is True
        assert corr.expression

    # Un-sourced client daily date -> auto-approved & replaced with ${__time(...)}; dob excluded
    assert "dc_report_date" in approved
    assert approved["dc_report_date"].correlation_type == "function"
    assert approved["dc_report_date"].expression == "${__time(yyyy-MM-dd,)}"
    assert "${__time(yyyy-MM-dd,)}" in result.jmx_xml
    assert "1992-05-14" in result.jmx_xml
    assert "dc_dob" not in review and "dc_dob" not in approved

    # Ambiguous plain word ("enterprise") from earlier JSON goes to Needs Review, NOT auto-applied
    assert "dc_plan" in review
    assert review["dc_plan"].validated is True
    assert '"plan":"enterprise"' in result.jmx_xml

    # Static business payloads remain untouched
    assert '"item":"widget-pro"' in result.jmx_xml
    assert '"qty":1' in result.jmx_xml

    # All approved tokens are substituted cleanly in final.jmx (including Authorization: Bearer)
    assert "DAILY_CSRF_91" not in result.jmx_xml
    assert "DAILY_XSRF_77" not in result.jmx_xml
    assert "TK_DAILY_55" not in result.jmx_xml
    assert "eyJhbGciOiJIUzI1NiJ9.dailyPayload123.sigXYZ99" not in result.jmx_xml
    assert "NONCE_9988AA" not in result.jmx_xml
    assert "SOAP_SESS_44" not in result.jmx_xml
    assert "LINK_776655" not in result.jmx_xml
    assert "Bearer ${dc_access_token}" in result.jmx_xml
    assert "/api/order/${dc_order_id}" in result.jmx_xml
    assert "${dc_business_date}" in result.jmx_xml
    assert "${dc_session_key}" in result.jmx_xml

    # Valid JMX XML, no status code assertions, and custom body assertion message with dp_user
    root = etree.fromstring(result.jmx_xml.encode("utf-8"))
    assert root.tag == "jmeterTestPlan"
    assert "Assertion.response_code" not in result.jmx_xml
    assert "AS_Status_" not in result.jmx_xml
    custom_msgs = root.xpath(
        ".//ResponseAssertion//stringProp[@name='Assertion.custom_message']/text()"
    )
    assert (
        'Expected to contain "<title>Portal</title>" || ${dp_user} || ${__threadGroupName()} '
        "|| ${__samplerName()} || ${__BeanShell(vars.getIteration();,)}"
    ) in custom_msgs


def test_multipart_same_value_token_correlated(tmp_path: Path) -> None:
    host = "http://app.example.local:8080"
    mp_body = (
        "--bnd123\r\n"
        'Content-Disposition: form-data; name="csrf"\r\n\r\n'
        "MP_DAILY_TOK_77\r\n"
        "--bnd123--\r\n"
    )
    xml = _wrap_test_results(
        [
            _http_sample_xml(
                ts=1700000000000,
                t=40,
                lb="/form",
                rc="200",
                rm="OK",
                url=f"{host}/form",
                method="GET",
                query_string="",
                request_header="Host: app.example.local:8080\n",
                response_header="HTTP/1.1 200 OK\nContent-Type: application/json\n",
                response_data='{"uploadCsrf":"MP_DAILY_TOK_77"}',
            ),
            _http_sample_xml(
                ts=1700000001000,
                t=50,
                lb="/upload",
                rc="200",
                rm="OK",
                url=f"{host}/upload",
                method="POST",
                query_string=mp_body,
                request_header=(
                    "Host: app.example.local:8080\n"
                    "Content-Type: multipart/form-data; boundary=bnd123\n"
                ),
                response_header="HTTP/1.1 200 OK\nContent-Type: application/json\n",
                response_data='{"ok":true}',
            ),
        ]
    )
    p1 = tmp_path / "mp.xml"
    p1.write_text(xml, encoding="utf-8")
    res = run_pipeline(p1)
    assert res.run1_kept[1].body_type == BodyType.MULTIPART
    assert any(
        c.var_name == "dc_upload_csrf" and c.status == CorrelationStatus.APPROVED
        for c in res.correlations
    )
    assert "MP_DAILY_TOK_77" not in res.jmx_xml
    assert "${dc_upload_csrf}" in res.jmx_xml
    assert "Assertion.response_code" not in res.jmx_xml
    assert (
        'Expected to contain "uploadCsrf" || ${__threadGroupName()} || ${__samplerName()} '
        "|| ${__BeanShell(vars.getIteration();,)}"
    ) in res.jmx_xml
    assert "|| ${dp_" not in res.jmx_xml


def test_cli_single_run_and_no_same_value_flag(tmp_path: Path) -> None:
    p1 = tmp_path / "single.xml"
    p1.write_text(_build_comprehensive_same_day_jtl(0), encoding="utf-8")

    out_on = tmp_path / "out_on"
    res_on = CliRunner().invoke(cli_app, ["run", "--run1", str(p1), "--out", str(out_on)])
    assert res_on.exit_code == 0, res_on.output
    jmx_on = (out_on / "enhanced script" / "final.jmx").read_text(encoding="utf-8")
    assert "${dc_access_token}" in jmx_on
    assert "DAILY_CSRF_91" not in jmx_on

    out_off = tmp_path / "out_off"
    res_off = CliRunner().invoke(
        cli_app, ["run", "--run1", str(p1), "--no-same-value", "--out", str(out_off)]
    )
    assert res_off.exit_code == 0, res_off.output
    jmx_off = (out_off / "enhanced script" / "final.jmx").read_text(encoding="utf-8")
    assert "${dc_access_token}" not in jmx_off
    assert "DAILY_CSRF_91" in jmx_off


def test_api_single_run_upload_and_same_value_toggle(tmp_path: Path) -> None:
    jtl_bytes = _build_comprehensive_same_day_jtl(0).encode("utf-8")
    app = create_app(data_dir=tmp_path / "data")
    with TestClient(app) as client:
        pid = client.post("/api/projects", json={"name": "Same-Day Project"}).json()["id"]

        # Upload ONLY run1 (run2 omitted)
        resp = client.post(
            f"/api/projects/{pid}/jobs",
            files={"run1": ("same_day.xml", jtl_bytes, "application/xml")},
        )
        assert resp.status_code == 201
        job_id = resp.json()["id"]
        assert resp.json()["mode"] == "FULL"

        assert client.post(f"/api/jobs/{job_id}/run").status_code == 200
        done = _wait_for_job(client, job_id)
        assert done["summary"]["correlations_approved"] >= 8
        jmx = client.get(f"/api/jobs/{job_id}/download/final.jmx").text
        assert "Bearer ${dc_access_token}" in jmx
        assert "DAILY_CSRF_91" not in jmx

        # Verify disabling detect_same_value_tokens skips same-value correlations
        job2_id = client.post(
            f"/api/projects/{pid}/jobs",
            files={"run1": ("same_day.xml", jtl_bytes, "application/xml")},
        ).json()["id"]
        assert (
            client.post(
                f"/api/jobs/{job2_id}/config",
                json={"detect_same_value_tokens": False, "detect_same_value_dates": False},
            ).status_code
            == 200
        )
        assert client.post(f"/api/jobs/{job2_id}/run").status_code == 200
        done2 = _wait_for_job(client, job2_id)
        assert done2["summary"]["correlations_approved"] == 0


def test_config_disable_same_value_tokens_programmatically(tmp_path: Path) -> None:
    p1 = tmp_path / "r1.xml"
    p1.write_text(_build_comprehensive_same_day_jtl(0), encoding="utf-8")
    cfg = CorrelateConfig.load(
        overrides={"correlation": {"detect_same_value_tokens": False}}
    )
    res = run_pipeline(p1, config=cfg)
    assert res.correlations == []


def _build_timestamp_test_jtl(epoch_ms: str) -> str:
    """Build JTL containing an epoch timestamp across query, header, compact JSON, and raw body."""
    ts = 1_796_021_340_000
    host = "http://app.example.local:8080"
    hdr = "Host: app.example.local:8080\nUser-Agent: Mozilla/5.0\n"

    s0 = _http_sample_xml(
        ts=ts,
        t=40,
        lb="/home",
        rc="200",
        rm="OK",
        url=f"{host}/home",
        method="GET",
        query_string="",
        request_header=hdr + "Accept: text/html\n",
        response_header="HTTP/1.1 200 OK\nContent-Type: text/html\n",
        response_data="<html><title>Portal Home</title><body>Welcome</body></html>",
    )
    s1 = _http_sample_xml(
        ts=ts + 1000,
        t=45,
        lb="/api/data",
        rc="200",
        rm="OK",
        url=f"{host}/api/data?_dc={epoch_ms}",
        method="GET",
        query_string="",
        request_header=hdr + f"X-Timestamp: {epoch_ms}\n",
        response_header="HTTP/1.1 200 OK\nContent-Type: application/json\n",
        response_data='{"status":"ok"}',
    )
    event_body = f'{{"ts":{epoch_ms},"trace":"req_{epoch_ms}","name":"click"}}'
    s2 = _http_sample_xml(
        ts=ts + 2000,
        t=50,
        lb="/api/event",
        rc="200",
        rm="OK",
        url=f"{host}/api/event",
        method="POST",
        query_string=event_body,
        request_header=hdr + "Content-Type: application/json\n",
        response_header="HTTP/1.1 200 OK\nContent-Type: application/json\n",
        response_data='{"accepted":true}',
        sampler_data=f"POST /api/event\n\nPOST data:\n{event_body}",
    )
    s3 = _http_sample_xml(
        ts=ts + 3000,
        t=30,
        lb="/api/rawts",
        rc="200",
        rm="OK",
        url=f"{host}/api/rawts",
        method="POST",
        query_string=epoch_ms,
        request_header=hdr + "Content-Type: text/plain\n",
        response_header="HTTP/1.1 200 OK\nContent-Type: text/plain\n",
        response_data="recorded",
        sampler_data=f"POST /api/rawts\n\nPOST data:\n{epoch_ms}",
    )
    return _wrap_test_results([s0, s1, s2, s3])


def test_epoch_ms_timestamp_1796021341508_auto_replaced_with_time_fn(tmp_path: Path) -> None:
    p1 = tmp_path / "ts_r1.xml"
    p2 = tmp_path / "ts_r2.xml"
    p1.write_text(_build_timestamp_test_jtl("1796021341508"), encoding="utf-8")
    p2.write_text(_build_timestamp_test_jtl("1796021999123"), encoding="utf-8")

    # Test both two-run diff and single-run detection
    for res in (run_pipeline(p1, p2), run_pipeline(p1)):
        approved = [c for c in res.correlations if c.status == CorrelationStatus.APPROVED]
        assert approved, "Expected auto-approved client timestamp functions"
        assert {c.var_name: c.expression for c in approved} == {
            "dc_dc": "${__time(,)}",
            "dc_x_timestamp": "${__time(,)}",
            "dc_ts": "${__time(,)}",
            "dc_trace": "req_${__time(,)}",
            "dc_body": "${__time(,)}",
        }
        assert all(c.correlation_type == "function" for c in approved)
        assert "1796021341508" not in res.jmx_xml
        assert "${__time(,)}" in res.jmx_xml
        assert "req_${__time(,)}" in res.jmx_xml
        assert '{"ts":${__time(,)},"trace":"req_${__time(,)}","name":"click"}' in res.jmx_xml
        # Status code assertions must be completely omitted; body assertion retained
        assert "Assertion.response_code" not in res.jmx_xml
        assert "AS_Status_" not in res.jmx_xml
        assert "Assertion.response_data" in res.jmx_xml


def test_server_returned_epoch_ms_prefers_correlation_over_time_fn(tmp_path: Path) -> None:
    def _build_server_ts_jtl(epoch_ms: str) -> str:
        ts = 1_796_021_340_000
        host = "http://app.example.local:8080"
        hdr = "Host: app.example.local:8080\n"
        s0 = _http_sample_xml(
            ts=ts,
            t=40,
            lb="/api/init",
            rc="200",
            rm="OK",
            url=f"{host}/api/init",
            method="GET",
            query_string="",
            request_header=hdr,
            response_header="HTTP/1.1 200 OK\nContent-Type: application/json\n",
            response_data=f'{{"serverTs":{epoch_ms},"status":"ready"}}',
        )
        body = f'{{"serverTs":{epoch_ms}}}'
        s1 = _http_sample_xml(
            ts=ts + 1000,
            t=45,
            lb="/api/confirm",
            rc="200",
            rm="OK",
            url=f"{host}/api/confirm",
            method="POST",
            query_string=body,
            request_header=hdr + "Content-Type: application/json\n",
            response_header="HTTP/1.1 200 OK\nContent-Type: application/json\n",
            response_data='{"confirmed":true}',
            sampler_data=f"POST /api/confirm\n\nPOST data:\n{body}",
        )
        return _wrap_test_results([s0, s1])

    p1 = tmp_path / "srv_r1.xml"
    p2 = tmp_path / "srv_r2.xml"
    p1.write_text(_build_server_ts_jtl("1796021341508"), encoding="utf-8")
    p2.write_text(_build_server_ts_jtl("1796029999000"), encoding="utf-8")

    res = run_pipeline(p1, p2)
    server_corrs = [
        c
        for c in res.correlations
        if c.status == CorrelationStatus.APPROVED and c.source_request_index is not None
    ]
    assert server_corrs, "Expected server-response correlation for serverTs"
    assert server_corrs[0].source_request_index == 0
    assert server_corrs[0].expression == "$.serverTs"
    assert "1796021341508" not in res.jmx_xml
    assert "${__time(,)}" not in res.jmx_xml
    assert f"${{{server_corrs[0].var_name}}}" in res.jmx_xml
    assert "Assertion.response_code" not in res.jmx_xml


def test_filters_hosts_extensions_matrix_globs_and_query_params() -> None:
    reqs = [
        Request(index=0, host="analytics.example.com", path="/collect"),
        Request(index=1, host="myexample.com", path="/api/items"),
        Request(index=2, host="tracker.example.org", path="/ping"),
        Request(index=3, host="app.internal.local", path="/styles/main.css;jsessionid=ABC123"),
        Request(index=4, host="app.internal.local", path="/static/app.js"),
        Request(index=5, host="app.internal.local", path="/assets/favicon.ico"),
        Request(
            index=6,
            host="app.internal.local",
            path="/search",
            query_params=[("utm_source", "ads"), ("q", "shoes")],
        ),
        Request(index=7, host="api.app.internal.local", path="/v1/orders", body_type=BodyType.NONE),
    ]
    cfg = FilterConfig(
        include_hosts=[],
        exclude_hosts=["example.com", "https://Tracker.Example.org:8443/collect"],
        exclude_extensions=[".css", "*.js"],
        exclude_url_regex=["*favicon*", r"utm_source="],
        exclude_content_types=[],
    )
    kept, filtered = filter_requests(reqs, cfg)
    assert [r.host for r in kept] == ["myexample.com", "api.app.internal.local"]
    assert [r.index for r in kept] == [0, 1]
    rules = {f.request.index: f.rule for f in filtered}
    assert rules[0].startswith("exclude_hosts:")
    assert rules[2].startswith("exclude_hosts:")
    assert rules[3].startswith("exclude_extensions:")
    assert rules[4].startswith("exclude_extensions:")
    assert rules[5].startswith("exclude_url_regex:")
    assert rules[6].startswith("exclude_url_regex:")

    # Verify include_hosts allowlist keeps domain + subdomain and excludes non-matching hosts
    allow_cfg = FilterConfig(
        include_hosts=["app.internal.local"],
        exclude_hosts=[],
        exclude_extensions=[],
        exclude_url_regex=[],
        exclude_content_types=[],
    )
    kept_allow, filtered_allow = filter_requests(reqs, allow_cfg)
    assert [r.path for r in kept_allow] == [
        "/styles/main.css;jsessionid=ABC123",
        "/static/app.js",
        "/assets/favicon.ico",
        "/search",
        "/v1/orders",
    ]
    assert all(f.rule == "include_hosts" for f in filtered_allow)


def test_restored_run1_indices_restores_matching_run2_and_settings_parsed_endpoint(
    tmp_path: Path,
) -> None:
    def _build_filter_jtl() -> str:
        ts = 1_796_021_340_000
        host = "http://app.example.local:8080"
        hdr = "Host: app.example.local:8080\n"
        s0 = _http_sample_xml(
            ts=ts,
            t=20,
            lb="/home",
            rc="200",
            rm="OK",
            url=f"{host}/home",
            method="GET",
            query_string="",
            request_header=hdr,
            response_header="HTTP/1.1 200 OK\nContent-Type: text/html\n",
            response_data="<html><body>Home</body></html>",
        )
        s1 = _http_sample_xml(
            ts=ts + 200,
            t=15,
            lb="/static/boot.js",
            rc="200",
            rm="OK",
            url=f"{host}/static/boot.js",
            method="GET",
            query_string="",
            request_header=hdr,
            response_header="HTTP/1.1 200 OK\nContent-Type: application/javascript\n",
            response_data="console.log('boot');",
        )
        return _wrap_test_results([s0, s1])

    p1 = tmp_path / "f1.xml"
    p2 = tmp_path / "f2.xml"
    p1.write_text(_build_filter_jtl(), encoding="utf-8")
    p2.write_text(_build_filter_jtl(), encoding="utf-8")

    initial = run_pipeline(p1, p2)
    assert [f.request.index for f in initial.filtered_run1] == [1]

    restored = run_pipeline(p1, p2, restored_run1_indices={1})
    assert restored.filtered_run1 == []
    assert [r.path for r in restored.run1_kept] == ["/home", "/static/boot.js"]
    assert restored.alignment is not None
    assert restored.alignment.passed is True
    assert restored.alignment.unmatched_run1 == []
    assert restored.alignment.unmatched_run2 == []

    # Also test POST /api/jobs/{job_id}/filters/preview & GET /api/settings/parsed
    app = create_app(data_dir=tmp_path / "data_preview")
    with TestClient(app) as client:
        s_resp = client.get("/api/settings/parsed")
        assert s_resp.status_code == 200
        assert "OPTIONS" in s_resp.json()["filters"]["exclude_methods"]

        pid = client.post("/api/projects", json={"name": "Filter Preview"}).json()["id"]
        job_id = client.post(
            f"/api/projects/{pid}/jobs",
            files={
                "run1": ("f1.xml", p1.read_bytes(), "application/xml"),
                "run2": ("f2.xml", p2.read_bytes(), "application/xml"),
            },
        ).json()["id"]

        pv = client.post(f"/api/jobs/{job_id}/filters/preview", json={})
        assert pv.status_code == 200
        pv_data = pv.json()
        assert pv_data["total_run1"] == 2
        assert pv_data["kept_run1"] == 1
        assert pv_data["filtered_run1"] == 1
        assert pv_data["alignment_passed"] is True
        assert pv_data["hosts"][0]["host"] == "app.example.local"

        # Restricting exclude_extensions=[] keeps /static/boot.js
        pv2 = client.post(
            f"/api/jobs/{job_id}/filters/preview",
            json={"exclude_extensions": [], "exclude_content_types": []},
        )
        assert pv2.status_code == 200
        assert pv2.json()["kept_run1"] == 2


def test_https_dp_port_443_options_filtered_multi_regex_comment_and_cli_inspect(
    tmp_path: Path,
) -> None:
    def _build_https_jtl(tok: str) -> str:
        ts = 1_796_030_000_000
        host = "https://portal.sunline.test"
        hdr = "Host: portal.sunline.test\n"
        # Multiple hidden inputs so RegexExtractor picks Match No. > 1 and reports total Match Count
        html = (
            "<html><head><title>Sunline BDS System</title></head><body>"
            '<input type="hidden" name="csrf" value="DUMMY_0" />'
            f'<input type="hidden" name="csrf" value="{tok}" />'
            '<input type="hidden" name="csrf" value="DUMMY_2" />'
            "</body></html>"
        )
        s_opt = _http_sample_xml(
            ts=ts - 100,
            t=5,
            lb="/api/submit",
            rc="204",
            rm="No Content",
            url=f"{host}/api/submit",
            method="OPTIONS",
            query_string="",
            request_header=hdr,
            response_header="HTTP/1.1 204 No Content\n",
            response_data="",
        )
        s0 = _http_sample_xml(
            ts=ts,
            t=30,
            lb="/portal",
            rc="200",
            rm="OK",
            url=f"{host}/portal",
            method="GET",
            query_string="",
            request_header=hdr,
            response_header="HTTP/1.1 200 OK\nContent-Type: text/html\n",
            response_data=html,
        )
        s1 = _http_sample_xml(
            ts=ts + 500,
            t=40,
            lb="/api/submit",
            rc="200",
            rm="OK",
            url=f"{host}/api/submit",
            method="POST",
            query_string=f"csrf={tok}",
            request_header=hdr + "Content-Type: application/x-www-form-urlencoded\n",
            response_header="HTTP/1.1 200 OK\nContent-Type: application/json\n",
            response_data='{"status":"saved"}',
            sampler_data=f"POST /api/submit\n\nPOST data:\ncsrf={tok}",
        )
        s_cdn = _http_sample_xml(
            ts=ts + 600,
            t=10,
            lb="/metrics",
            rc="200",
            rm="OK",
            url="https://telemetry.google-analytics.com/collect",
            method="POST",
            query_string="t=pageview",
            request_header="Host: telemetry.google-analytics.com\n",
            response_header="HTTP/1.1 200 OK\nContent-Type: text/plain\n",
            response_data="1",
        )
        return _wrap_test_results([s_opt, s0, s1, s_cdn])

    p1 = tmp_path / "https_r1.xml"
    p2 = tmp_path / "https_r2.xml"
    p1.write_text(_build_https_jtl("CSRF_TOK_1111"), encoding="utf-8")
    p2.write_text(_build_https_jtl("CSRF_TOK_2222"), encoding="utf-8")

    # Verify CLI inspect-filters command
    cli_res = CliRunner().invoke(
        cli_app, ["inspect-filters", "--run1", str(p1), "--run2", str(p2), "--json"]
    )
    assert cli_res.exit_code == 0, cli_res.output
    assert '"portal.sunline.test"' in cli_res.output
    assert '"kept_run1": 2' in cli_res.output

    res = run_pipeline(p1, p2)
    assert [f.rule for f in res.filtered_run1] == [
        "exclude_methods:OPTIONS",
        "exclude_hosts:*google-analytics.com",
    ]
    assert len(res.run1_kept) == 2

    root = etree.fromstring(res.jmx_xml.encode("utf-8"))
    udv_map = {
        a.findtext("stringProp[@name='Argument.name']"): a.findtext(
            "stringProp[@name='Argument.value']"
        )
        for a in root.xpath(
            ".//TestPlan/elementProp[@name='TestPlan.user_defined_variables']"
            "//elementProp[@elementType='Argument']"
        )
    }
    assert udv_map["SCR01_thread"] == "1"
    assert udv_map["SCR01_iteration"] == "1"
    assert udv_map["dp_protocol"] == "https"
    assert udv_map["dp_host"] == "portal.sunline.test"
    assert udv_map["dp_port"] == "443"

    req_def = root.find(".//ConfigTestElement[@testname='HTTP Request Defaults']")
    assert req_def is not None
    assert req_def.findtext("stringProp[@name='HTTPSampler.protocol']") == "${dp_protocol}"
    assert req_def.findtext("stringProp[@name='HTTPSampler.domain']") == "${dp_host}"
    assert req_def.findtext("stringProp[@name='HTTPSampler.port']") == "${dp_port}"

    rx = root.find(".//RegexExtractor")
    assert rx is not None
    assert rx.findtext("stringProp[@name='RegexExtractor.match_number']") == "2"
    comment = rx.findtext("stringProp[@name='TestPlan.comments']")
    assert comment is not None
    assert "Match No.: 2" in comment
    assert "Match Count: 3 (Run 1: 3, Run 2: 3)" in comment
    assert "Used in req(s): 2" in comment
    _ = escape("ok")


def test_transaction_sample_wrapper_unwrapping_samplerdata_url_and_zero_kept_diagnostic(
    tmp_path: Path,
) -> None:
    from correlateiq.pipeline import PipelineError

    # JTL wrapped inside <sample> Transaction Controller parent (empty outer <java.net.URL>)
    # plus second sample with empty <java.net.URL> where URL sits in <samplerData>
    rd_html = (
        "&lt;html&gt;&lt;title&gt;Sign In&lt;/title&gt;"
        "&lt;input type=&quot;hidden&quot; name=&quot;csrf&quot; "
        "value=&quot;WRAP_CSRF_88&quot;/&gt;&lt;/html&gt;"
    )
    wrapped_jtl = f"""<?xml version="1.0" encoding="UTF-8"?>
<testResults version="1.2">
  <sample t="90" lt="0" ts="1796030000000" s="true" lb="T01_Login" rc="200" rm="OK">
    <httpSample t="40" lt="35" ts="1796030000000" s="true" lb="/login" rc="200" rm="OK">
      <responseHeader class="java.lang.String">HTTP/1.1 200 OK
Content-Type: text/html
</responseHeader>
      <requestHeader class="java.lang.String">Host: app.mycrl.internal
</requestHeader>
      <responseData class="java.lang.String">{rd_html}</responseData>
      <method class="java.lang.String">GET</method>
      <queryString class="java.lang.String"></queryString>
      <samplerData class="java.lang.String">GET https://app.mycrl.internal/login</samplerData>
      <java.net.URL></java.net.URL>
    </httpSample>
    <httpSample t="50" lt="40" ts="1796030001000" s="true" lb="/auth" rc="200" rm="OK">
      <responseHeader class="java.lang.String">HTTP/1.1 200 OK
Content-Type: application/json
</responseHeader>
      <requestHeader class="java.lang.String">Host: app.mycrl.internal
Content-Type: application/x-www-form-urlencoded
</requestHeader>
      <responseData class="java.lang.String">{{"status":"ok"}}</responseData>
      <method class="java.lang.String">POST</method>
      <queryString class="java.lang.String">user=alice&amp;csrf=WRAP_CSRF_88</queryString>
      <samplerData class="java.lang.String">POST https://app.mycrl.internal/auth

POST data:
user=alice&amp;csrf=WRAP_CSRF_88</samplerData>
      <java.net.URL></java.net.URL>
    </httpSample>
  </sample>
</testResults>
"""
    p1 = tmp_path / "wrapped.xml"
    p1.write_text(wrapped_jtl, encoding="utf-8")

    res = run_pipeline(p1)
    assert len(res.run1_kept) == 2
    assert res.run1_kept[0].host == "app.mycrl.internal"
    assert res.run1_kept[0].protocol == "https"
    assert "${dc_csrf_token}" in res.jmx_xml
    assert "WRAP_CSRF_88" not in res.jmx_xml
    assert "dp_port" in res.jmx_xml and ">443<" in res.jmx_xml

    # When include_hosts excludes everything, error must clearly explain the matching rule & host
    strict_cfg = CorrelateConfig.load(
        overrides={"filters": {"include_hosts": ["other.example.com"]}}
    )
    try:
        run_pipeline(p1, config=strict_cfg)
        raise AssertionError("Expected PipelineError when include_hosts filters all requests")
    except PipelineError as exc:
        msg = str(exc)
        assert "include_hosts (2)" in msg
        assert "app.mycrl.internal" in msg


def test_include_hosts_supports_jmeter_regex_and_default_ad_pixel_filters() -> None:
    reqs = [
        Request(index=0, host="www.spicejet.com", path="/api/v1/search"),
        Request(index=1, host="px.ads.linkedin.com", path="/collect"),
        Request(index=2, host="www.facebook.com", path="/tr", query_params=[("id", "999")]),
        Request(index=3, host="www.facebook.com", path="/widget"),
    ]
    # JMeter-style regex in Include Hosts must match www.spicejet.com (with or without quotes)
    for pat in (r".*spicejet\.com.*", r'".*spicejet\.com.*"', r"spicejet.com"):
        cfg = FilterConfig(include_hosts=[pat], exclude_hosts=[], exclude_extensions=[])
        kept, filtered = filter_requests(reqs, cfg)
        assert [r.host for r in kept] == ["www.spicejet.com"]
        assert len(filtered) == 3

    # Default config without manual include_hosts automatically removes px.ads.linkedin.com
    # and Facebook /tr tracker pixels
    def_kept, def_filtered = filter_requests(reqs, FilterConfig())
    assert [r.host for r in def_kept] == ["www.spicejet.com", "www.facebook.com"]
    assert {f.request.index for f in def_filtered} == {1, 2}
