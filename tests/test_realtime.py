"""Tests for incremental real-time dynamic value correlation and NDJSON worker."""

from __future__ import annotations

import io
import json
from pathlib import Path

from lxml import etree

from correlateiq.config import CorrelateConfig
from correlateiq.grouping import group_transactions
from correlateiq.jmx_writer import generate_jmx
from correlateiq.model import ExtractorType
from correlateiq.realtime import LiveSamplePayload, RealTimeSession, run_ndjson_worker


def test_realtime_incremental_correlation_all_extractors_and_false_positives() -> None:
    session = RealTimeSession(CorrelateConfig.load())
    host = "https://app.example.local"
    base_hdr = "Host: app.example.local\nUser-Agent: Mozilla/5.0\n"

    # 0. Static asset filtered out without entering kept index
    s_css = LiveSamplePayload(
        sample_id="s_css",
        ts=1700000000000,
        t=10,
        label="/static/app.css",
        rc="200",
        url=f"{host}/static/app.css",
        method="GET",
        request_header_raw=base_hdr,
        response_header_raw="HTTP/1.1 200 OK\nContent-Type: text/css\n",
        response_data="body { color: #000; }",
    )
    r_css = session.process_sample(s_css)
    assert r_css.kept is False
    assert r_css.filter_rule.startswith("exclude_extensions:")

    # 1. GET /boot: HTML input (CSS Selector), HTML span bookingRef (CSS Selector),
    #    inline <script> nonce (Boundary), Set-Cookie XSRF-TOKEN (Regex) + JSESSIONID (managed)
    boot_html = (
        "<!DOCTYPE html><html><head><title>Portal</title>"
        '<script>window.__BOOT__={"apiNonce":"NONCE_9988AA"};</script>'
        "</head><body>"
        '<span id="bookingCode">BK-7741</span>'
        '<form method="POST" action="/login">'
        '<input type="hidden" name="csrf" value="DAILY_CSRF_91" />'
        "</form>"
        "</body></html>"
    )
    s0 = LiveSamplePayload(
        sample_id="s0",
        ts=1700000000100,
        t=40,
        label="/boot",
        rc="200",
        url=f"{host}/boot",
        method="GET",
        request_header_raw=base_hdr + "Accept: text/html\n",
        response_header_raw=(
            "HTTP/1.1 200 OK\nContent-Type: text/html\n"
            "Set-Cookie: JSESSIONID=MGD_SESS_001; Path=/\n"
            "Set-Cookie: XSRF-TOKEN=DAILY_XSRF_77; Path=/\n"
        ),
        response_data=boot_html,
    )
    r0 = session.process_sample(s0)
    assert r0.kept is True
    assert r0.add_extractors == []
    assert r0.replacements == []

    # 2. POST /login: sends csrf (form), X-XSRF-TOKEN (header), user=alice, and Cookie JSESSIONID
    #    Returns JWT in JSON + Location ticket + static word "enterprise"
    jwt_val = "eyJhbGciOiJIUzI1NiJ9.livePayload123.sigXYZ99"
    s1 = LiveSamplePayload(
        sample_id="s1",
        ts=1700000001000,
        t=55,
        label="/login",
        rc="302",
        url=f"{host}/login",
        method="POST",
        query_string="username=alice&csrf=DAILY_CSRF_91",
        request_header_raw=(
            base_hdr
            + "Content-Type: application/x-www-form-urlencoded\n"
            + "X-XSRF-TOKEN: DAILY_XSRF_77\n"
            + "Cookie: JSESSIONID=MGD_SESS_001\n"
        ),
        response_header_raw=(
            "HTTP/1.1 302 Found\n"
            "Content-Type: application/json\n"
            f"Location: {host}/cb?ticket=TK_LIVE_55\n"
        ),
        response_data=(
            f'{{"access_token":"{jwt_val}","plan":"enterprise","status":"ok"}}'
        ),
    )
    r1 = session.process_sample(s1)
    assert r1.kept is True
    ext_by_var = {e.var_name: e for e in r1.add_extractors}
    # Managed JSESSIONID Cookie -> Cookie must NOT emit redundant extractor
    assert "dc_jsessionid" not in ext_by_var
    assert "dc_csrf_token" in ext_by_var
    assert ext_by_var["dc_csrf_token"].extractor_type == ExtractorType.CSS
    assert ext_by_var["dc_csrf_token"].expression == "input[name='csrf']"
    assert ext_by_var["dc_csrf_token"].css_attribute == "value"
    assert ext_by_var["dc_csrf_token"].source_sample_id == "s0"

    assert "dc_x_xsrf_token" in ext_by_var
    assert ext_by_var["dc_x_xsrf_token"].extractor_type == ExtractorType.REGEX
    assert ext_by_var["dc_x_xsrf_token"].scope_target == "headers"

    rep_vars = {rep.replacement for rep in r1.replacements}
    assert "${dc_csrf_token}" in rep_vars
    assert "${dc_x_xsrf_token}" in rep_vars
    assert all("alice" not in rep.literal_value for rep in r1.replacements if not rep.is_parameter)
    assert any(
        rep.is_parameter
        and rep.replacement == "${dp_username}"
        and rep.literal_value == "alice"
        for rep in r1.replacements
    )
    assert len(r1.parameters) == 1
    assert r1.parameters[0].field == "dp_username"
    assert r1.parameters[0].run1_value == "alice"
    assert r1.users_csv == "dp_username\nalice\nalice\n"
    assert r1.endpoint_defaults is not None
    assert r1.endpoint_defaults.host == "app.example.local"
    assert r1.endpoint_defaults.protocol == "https"
    assert r1.endpoint_defaults.port == "443"
    assert r1.sampler_path_slug == "login"

    # 3. POST /api/order: uses JWT (Bearer), ticket (query), nonce (JSON), bookingCode (path),
    #    plus client epoch ms timestamp and static "enterprise" (false positive must be ignored!)
    s2 = LiveSamplePayload(
        sample_id="s2",
        ts=1700000005000,
        t=60,
        label="/api/order/BK-7741",
        rc="201",
        url=f"{host}/api/order/BK-7741?ticket=TK_LIVE_55&_dc=1796021341508",
        method="POST",
        query_string='{"nonce":"NONCE_9988AA","plan":"enterprise","item":"widget-pro"}',
        request_header_raw=(
            base_hdr
            + "Content-Type: application/json\n"
            + f"Authorization: Bearer {jwt_val}\n"
        ),
        response_header_raw="HTTP/1.1 201 Created\nContent-Type: application/json\n",
        response_data='{"bookingId":"BKG90210","status":"created"}',
    )
    r2 = session.process_sample(s2)
    ext2 = {e.var_name: e for e in r2.add_extractors}
    assert ext2["dc_access_token"].extractor_type == ExtractorType.JSON
    assert ext2["dc_access_token"].expression == "$.access_token"
    assert ext2["dc_access_token"].source_sample_id == "s1"

    assert ext2["dc_api_nonce"].extractor_type == ExtractorType.BOUNDARY
    assert ext2["dc_api_nonce"].left_boundary
    assert ext2["dc_api_nonce"].right_boundary
    assert ext2["dc_api_nonce"].source_sample_id == "s0"

    assert ext2["dc_booking_code"].extractor_type == ExtractorType.CSS
    assert ext2["dc_booking_code"].expression == "#bookingCode"
    assert ext2["dc_booking_code"].css_attribute == ""

    assert "dc_ticket" in ext2
    assert "dc_plan" not in ext2  # plain word false positive avoided

    rep2 = {rep.field_name: rep.replacement for rep in r2.replacements}
    assert rep2["Authorization_token"] == "${dc_access_token}"
    assert rep2["ticket"] == "${dc_ticket}"
    assert rep2["nonce"] == "${dc_api_nonce}"
    assert rep2["orderId"] == "${dc_booking_code}"
    assert rep2["_dc"] == "${__time(,)}"

    # 4. GET /api/bookings/BKG90210: reuses JWT (MUST NOT add duplicate extractor on s1!)
    #    and correlates bookingId from s2 via JSON Extractor
    s3 = LiveSamplePayload(
        sample_id="s3",
        ts=1700000006000,
        t=30,
        label="/api/bookings/BKG90210",
        rc="200",
        url=f"{host}/api/bookings/BKG90210",
        method="GET",
        request_header_raw=base_hdr + f"Authorization: Bearer {jwt_val}\n",
        response_header_raw="HTTP/1.1 200 OK\nContent-Type: application/json\n",
        response_data='{"bookingId":"BKG90210","ok":true}',
    )
    r3 = session.process_sample(s3)
    ext3 = {e.var_name: e for e in r3.add_extractors}
    assert "dc_access_token" not in ext3  # deduplicated!
    assert "dc_booking_id" in ext3
    assert ext3["dc_booking_id"].extractor_type == ExtractorType.JSON
    assert ext3["dc_booking_id"].expression == "$.bookingId"
    assert ext3["dc_booking_id"].source_sample_id == "s2"

    rep3 = {rep.field_name: rep.replacement for rep in r3.replacements}
    assert rep3["Authorization_token"] == "${dc_access_token}"
    assert rep3["bookingsId"] == "${dc_booking_id}"

    # Verify generated JMX contains all 4 JMeter extractor elements cleanly
    txs = group_transactions(session.kept_requests, session.correlations)
    jmx = generate_jmx(
        requests=session.kept_requests,
        transactions=txs,
        correlations=session.correlations,
        parameters=[],
        common_headers={},
        default_protocol="https",
        default_host="app.example.local",
        default_port=None,
    )
    root = etree.fromstring(jmx.encode("utf-8"))
    assert len(root.xpath(".//JSONPostProcessor")) == 2
    assert len(root.xpath(".//HtmlExtractor")) == 2
    assert len(root.xpath(".//BoundaryExtractor")) == 1
    assert len(root.xpath(".//RegexExtractor")) == 2


def test_realtime_disabled_redirect_hop_and_xml_boundary() -> None:
    session = RealTimeSession(CorrelateConfig.load())
    host = "https://sso.example.local"

    # Initial 302 redirect sampler (enabled)
    r_302 = session.process_sample(
        LiveSamplePayload(
            sample_id="s_auth",
            ts=1700000000000,
            t=20,
            label="/sso/start",
            rc="302",
            url=f"{host}/sso/start",
            method="GET",
            request_header_raw="Host: sso.example.local\n",
            response_header_raw=f"HTTP/1.1 302 Found\nLocation: {host}/sso/callback\n",
            response_data="",
        )
    )
    assert r_302.kept is True

    # Follow-up disabled redirect hop returning XML SessionKey
    r_hop = session.process_sample(
        LiveSamplePayload(
            sample_id="s_hop",
            ts=1700000000030,
            t=25,
            label="/sso/callback",
            rc="200",
            url=f"{host}/sso/callback",
            method="GET",
            request_header_raw="Host: sso.example.local\n",
            response_header_raw="HTTP/1.1 200 OK\nContent-Type: application/xml\n",
            response_data="<AuthResp><SessionKey>XML_TOK_8877</SessionKey></AuthResp>",
            disabled_redirect_hop=True,
            parent_sample_id="s_auth",
        )
    )
    assert r_hop.kept is False
    assert r_hop.attached_to_parent_id == "s_auth"

    # Next sampler uses XML_TOK_8877 -> extractor attaches to parent with scope_all_subsamples
    r_use = session.process_sample(
        LiveSamplePayload(
            sample_id="s_use",
            ts=1700000000500,
            t=30,
            label="/api/profile",
            rc="200",
            url=f"{host}/api/profile",
            method="POST",
            query_string="<Req><SessionKey>XML_TOK_8877</SessionKey></Req>",
            request_header_raw="Host: sso.example.local\nContent-Type: application/xml\n",
            response_header_raw="HTTP/1.1 200 OK\nContent-Type: application/xml\n",
            response_data="<Resp><Ok>true</Ok></Resp>",
        )
    )
    assert len(r_use.add_extractors) == 1
    ext = r_use.add_extractors[0]
    assert ext.source_sample_id == "s_auth"
    assert ext.scope_all_subsamples is True
    assert ext.extractor_type == ExtractorType.BOUNDARY
    assert ext.left_boundary == "<SessionKey>"
    assert ext.right_boundary == "</SessionKey>"


def test_ndjson_worker_protocol_and_report_export(tmp_path: Path) -> None:
    commands = [
        {"type": "ping"},
        {"type": "start_session"},
        {
            "type": "process_sample",
            "sample": {
                "sample_id": "n0",
                "ts": 1700000000000,
                "t": 20,
                "label": "/token",
                "rc": "200",
                "url": "https://api.example.local/token",
                "method": "GET",
                "request_header_raw": "Host: api.example.local\n",
                "response_header_raw": "HTTP/1.1 200 OK\nContent-Type: application/json\n",
                "response_data": '{"txToken":"TX_LIVE_9001"}',
            },
        },
        {
            "type": "process_sample",
            "sample": {
                "sample_id": "n1",
                "ts": 1700000000500,
                "t": 30,
                "label": "/submit",
                "rc": "200",
                "url": "https://api.example.local/submit",
                "method": "POST",
                "query_string": '{"txToken":"TX_LIVE_9001"}',
                "request_header_raw": "Host: api.example.local\nContent-Type: application/json\n",
                "response_header_raw": "HTTP/1.1 200 OK\nContent-Type: application/json\n",
                "response_data": '{"done":true}',
            },
        },
        {"type": "export_reports", "out_dir": str(tmp_path / "rt_out")},
        {"type": "stop_session"},
        {"type": "shutdown"},
    ]
    in_buf = io.StringIO("\n".join(json.dumps(c) for c in commands) + "\n")
    out_buf = io.StringIO()

    run_ndjson_worker(stdin=in_buf, stdout=out_buf)

    frames = [json.loads(line) for line in out_buf.getvalue().splitlines() if line.strip()]
    types = [f["type"] for f in frames]
    assert types == [
        "ready",
        "pong",
        "session_started",
        "sample_result",
        "sample_result",
        "reports_exported",
        "session_stopped",
        "bye",
    ]
    second_sample = frames[4]
    assert second_sample["add_extractors"][0]["var_name"] == "dc_tx_token"
    assert second_sample["add_extractors"][0]["extractor_type"] == "JSONPostProcessor"
    assert second_sample["replacements"][0]["replacement"] == "${dc_tx_token}"
    assert frames[6]["correlation_count"] == 1
    assert (tmp_path / "rt_out" / "realtime_report.html").is_file()
    assert (tmp_path / "rt_out" / "realtime_report.csv").is_file()


def test_realtime_throughput_50_samples_is_fast() -> None:
    session = RealTimeSession(CorrelateConfig.load())
    total_ms = 0.0
    for i in range(50):
        tok = f"TOK_{i:04d}_AABBCC"
        prev_tok = f"TOK_{i - 1:04d}_AABBCC" if i > 0 else ""
        body = f'{{"prev":"{prev_tok}"}}' if i > 0 else "{}"
        res = session.process_sample(
            LiveSamplePayload(
                sample_id=f"s_{i}",
                ts=1700000000000 + i * 100,
                t=20,
                label=f"/step/{i}",
                rc="200",
                url=f"https://perf.example.local/step/{i}",
                method="POST",
                query_string=body,
                request_header_raw="Host: perf.example.local\nContent-Type: application/json\n",
                response_header_raw="HTTP/1.1 200 OK\nContent-Type: application/json\n",
                response_data=f'{{"token":"{tok}","items":[1,2,3]}}',
            )
        )
        total_ms += res.latency_ms
    assert len(session.correlations) == 49
    assert total_ms < 2000.0


def test_realtime_ignores_simple_numbers_and_filters_images() -> None:
    cfg = CorrelateConfig.load()
    assert cfg.realtime.script_prefix == "SCR01"
    assert cfg.realtime.transaction_pattern == "{tg}_T{nn}"
    assert cfg.realtime.sampler_pattern == "{tg}_T{nn}_R{seq}"

    session = RealTimeSession(cfg)
    host = "https://shop.example.local"
    base_hdr = "Host: shop.example.local\nUser-Agent: Mozilla/5.0\n"

    # Images (.jpg / .PNG with query strings) must always be filtered out cleanly
    for img_path in ("/iphone1.jpg", "/assets/BANNER.PNG?size=large"):
        res = session.process_sample(
            LiveSamplePayload(
                sample_id=f"img_{img_path}",
                ts=1700000000000,
                t=15,
                label=img_path,
                rc="200",
                url=f"{host}{img_path}",
                method="GET",
                request_header_raw=base_hdr,
                response_header_raw="HTTP/1.1 200 OK\nContent-Type: image/jpeg\n",
                response_data="",
            )
        )
        assert res.kept is False
        assert res.filter_rule.startswith("exclude_extensions:")

    # Response with simple 1-, 2-, 3-digit numbers & static plain words must not false-correlate
    s_boot = LiveSamplePayload(
        sample_id="s_boot",
        ts=1700000000100,
        t=25,
        label="/catalog",
        rc="200",
        url=f"{host}/catalog",
        method="GET",
        request_header_raw=base_hdr + "Accept: text/html\n",
        response_header_raw=(
            "HTTP/1.1 200 OK\nContent-Type: text/html\nX-Flag: plain\nX-Version: 10\n"
        ),
        response_data=(
            '<html><body><form>'
            '<input type="hidden" name="page" value="1" />'
            '<input type="hidden" name="limit" value="10" />'
            '<input type="hidden" name="code" value="250" />'
            '<input type="text" name="country" value="India" />'
            '</form></body></html>'
        ),
    )
    assert session.process_sample(s_boot).kept is True

    s_next = LiveSamplePayload(
        sample_id="s_next",
        ts=1700000000500,
        t=30,
        label="/search",
        rc="200",
        url=f"{host}/search?page=1&limit=10&code=250&country=India&flag=plain",
        method="GET",
        request_header_raw=base_hdr,
        response_header_raw="HTTP/1.1 200 OK\nContent-Type: application/json\n",
        response_data='{"count":10,"step":1,"status":"200","msg":"done"}',
    )
    r_next = session.process_sample(s_next)
    assert r_next.kept is True
    assert r_next.add_extractors == []
    assert r_next.replacements == []
    assert session.correlations == []

