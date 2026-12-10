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
            '<input type="hidden" name="pad_id" value="0001" />'
            '<input type="hidden" name="pad_ten" value="0010" />'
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
        url=f"{host}/search?page=1&pad_id=0001&pad_ten=0010&limit=10&code=250&country=India&flag=plain",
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


def test_realtime_deduplicates_already_correlated_var_and_value() -> None:
    session = RealTimeSession(CorrelateConfig.load())
    host = "https://shop.example.local"
    base_hdr = "Host: shop.example.local\nContent-Type: application/json\n"

    # 1. Response 0 returns bookingId = BKG90210
    s0 = LiveSamplePayload(
        sample_id="s0",
        ts=1700000000000,
        t=20,
        label="/create",
        rc="200",
        url=f"{host}/api/create",
        method="POST",
        request_header_raw=base_hdr,
        response_header_raw="HTTP/1.1 200 OK\nContent-Type: application/json\n",
        response_data='{"bookingId":"BKG90210"}',
    )
    assert session.process_sample(s0).kept is True

    # 2. Request 1 uses BKG90210 AND Response 1 echoes it under a different key ("refCode")
    s1 = LiveSamplePayload(
        sample_id="s1",
        ts=1700000000200,
        t=25,
        label="/confirm",
        rc="200",
        url=f"{host}/api/confirm",
        method="POST",
        query_string='{"bookingId":"BKG90210"}',
        request_header_raw=base_hdr,
        response_header_raw="HTTP/1.1 200 OK\nContent-Type: application/json\n",
        response_data='{"refCode":"BKG90210","status":"ok"}',
    )
    r1 = session.process_sample(s1)
    assert len(r1.add_extractors) == 1
    assert r1.add_extractors[0].var_name == "dc_booking_id"
    assert len(session.correlations) == 1
    assert session._correlated_var_values["dc_booking_id"] == "BKG90210"

    # 3. Request 2 uses BKG90210 again (even in a different param name) -> MUST NOT correlate again!
    s2 = LiveSamplePayload(
        sample_id="s2",
        ts=1700000000400,
        t=20,
        label="/receipt",
        rc="200",
        url=f"{host}/api/receipt?refCode=BKG90210",
        method="GET",
        request_header_raw=base_hdr,
        response_header_raw="HTTP/1.1 200 OK\nContent-Type: application/json\n",
        response_data='{"done":true}',
    )
    r2 = session.process_sample(s2)
    assert r2.add_extractors == []
    assert len(session.correlations) == 1
    assert len(r2.replacements) == 1
    assert r2.replacements[0].replacement == "${dc_booking_id}"


def test_realtime_post_response_correlates_into_subsequent_request_body() -> None:
    session = RealTimeSession(CorrelateConfig.load())
    host = "https://shop.example.local"
    json_hdr = "Host: shop.example.local\nContent-Type: application/json\n"

    # 1. POST /api/auth returns JSON with userId, accountNo, and nested sessionRef
    s_auth = LiveSamplePayload(
        sample_id="p_auth",
        ts=1700000000000,
        t=30,
        label="/api/auth",
        rc="200",
        url=f"{host}/api/auth",
        method="POST",
        query_string='{"username":"alice","password":"secret99"}',
        request_header_raw=json_hdr,
        response_header_raw="HTTP/1.1 200 OK\nContent-Type: application/json\n",
        response_data=(
            '{"userId":"482910","accountNo":"ACC-7721","profile":{"sessionRef":"sess_991a2b"}}'
        ),
    )
    assert session.process_sample(s_auth).kept is True

    # 2. POST /api/raw-token returns a bare text token body
    s_raw = LiveSamplePayload(
        sample_id="p_raw",
        ts=1700000000200,
        t=18,
        label="/api/raw-token",
        rc="200",
        url=f"{host}/api/raw-token",
        method="POST",
        request_header_raw=json_hdr,
        response_header_raw="HTTP/1.1 200 OK\nContent-Type: text/plain\n",
        response_data="RAW_POST_TOK_55",
    )
    assert session.process_sample(s_raw).kept is True

    # 3. POST /api/orders sends 4 response values in JSON body + user param + 2-digit number
    s_order = LiveSamplePayload(
        sample_id="p_order",
        ts=1700000000400,
        t=40,
        label="/api/orders",
        rc="201",
        url=f"{host}/api/orders",
        method="POST",
        query_string=(
            '{"userId":"482910","accountNo":"ACC-7721",'
            '"sessionRef":"sess_991a2b","token":"RAW_POST_TOK_55",'
            '"username":"alice","count":10}'
        ),
        request_header_raw=json_hdr,
        response_header_raw="HTTP/1.1 201 Created\nContent-Type: application/json\n",
        response_data='{"status":"created"}',
    )
    r_order = session.process_sample(s_order)
    rep_by_field = {rep.field_name: rep.replacement for rep in r_order.replacements}
    assert rep_by_field["userId"] == "${dc_user_id}"
    assert rep_by_field["accountNo"] == "${dc_account_no}"
    assert rep_by_field["sessionRef"] == "${dc_session_ref}"
    assert rep_by_field["token"] == "${dc_token}"
    assert rep_by_field["username"] == "${dp_username}"
    assert "count" not in rep_by_field
    assert len(r_order.add_extractors) == 4


def test_realtime_demoblaze_auth_token_into_cookie_json_body() -> None:
    session = RealTimeSession(CorrelateConfig.load())
    host = "https://api.demoblaze.com"
    json_hdr = "Host: api.demoblaze.com\nContent-Type: application/json\n"

    # 1. POST /login returns JSON scalar string `"Auth_token: YWRtaW4xNzk3NDM0\n"`
    s_login = LiveSamplePayload(
        sample_id="db_login",
        ts=1700000000000,
        t=25,
        label="/login",
        rc="200",
        url=f"{host}/login",
        method="POST",
        query_string='{"username":"admin","password":"secret"}',
        request_header_raw=json_hdr,
        response_header_raw="HTTP/1.1 200 OK\nContent-Type: application/json\n",
        response_data='"Auth_token: YWRtaW4xNzk3NDM0\\n"',
    )
    assert session.process_sample(s_login).kept is True

    # 2. POST /viewcart sends `"tokenp_=YWRtaW4xNzk3NDM0"` inside JSON body (and in Cookie)
    s_cart = LiveSamplePayload(
        sample_id="db_cart",
        ts=1700000000200,
        t=30,
        label="/viewcart",
        rc="200",
        url=f"{host}/viewcart",
        method="POST",
        query_string='{"cookie":"tokenp_=YWRtaW4xNzk3NDM0","flag":true}',
        request_header_raw=json_hdr + "Cookie: user=admin; tokenp_=YWRtaW4xNzk3NDM0\n",
        response_header_raw="HTTP/1.1 200 OK\nContent-Type: application/json\n",
        response_data='{"Items":[]}',
    )
    r_cart = session.process_sample(s_cart)
    assert len(r_cart.add_extractors) == 1
    assert r_cart.add_extractors[0].var_name == "dc_auth_token"
    assert any(
        rep.location == "body_json"
        and rep.literal_value == "YWRtaW4xNzk3NDM0"
        and rep.replacement == "${dc_auth_token}"
        for rep in r_cart.replacements
    )
    assert '"tokenp_=${dc_auth_token}"' in session.kept_requests[-1].body


def test_realtime_response_first_and_cross_request_parameterization() -> None:
    session = RealTimeSession(CorrelateConfig.load())
    host = "https://shop.example.local"
    json_hdr = "Host: shop.example.local\nContent-Type: application/json\n"

    # 0. GET /init returns server sessionToken + csrf (and plain static word "enterprise")
    s0 = LiveSamplePayload(
        sample_id="s0",
        ts=1700000000000,
        t=20,
        label="/init",
        rc="200",
        url=f"{host}/api/init",
        method="GET",
        request_header_raw=json_hdr,
        response_header_raw="HTTP/1.1 200 OK\nContent-Type: application/json\n",
        response_data='{"sessionToken":"SESS_889900","csrf":"CSRF_445566","plan":"enterprise"}',
    )
    assert session.process_sample(s0).kept is True

    # 1. POST /cart sends dynamic sessionToken PLUS client values never in any prior response:
    #    couponCode="SPRING2026" and productSku="SKU-9001" (not in hardcoded user-input field list)
    s1 = LiveSamplePayload(
        sample_id="s1",
        ts=1700000000200,
        t=30,
        label="/cart",
        rc="200",
        url=f"{host}/api/cart",
        method="POST",
        query_string=(
            '{"sessionToken":"SESS_889900","couponCode":"SPRING2026",'
            '"productSku":"SKU-9001","plan":"enterprise"}'
        ),
        request_header_raw=json_hdr,
        response_header_raw="HTTP/1.1 200 OK\nContent-Type: application/json\n",
        # Echoes both SESS_889900 and client-originated SPRING2026
        response_data='{"altSession":"SESS_889900","echoCoupon":"SPRING2026"}',
    )
    r1 = session.process_sample(s1)
    assert [e.var_name for e in r1.add_extractors] == ["dc_session_token"]
    assert len(session.correlations) == 1
    assert session.parameters == []

    # 2. POST /checkout reuses SESS_889900 AND passes SPRING2026 + SKU-9001 from s1
    s2 = LiveSamplePayload(
        sample_id="s2",
        ts=1700000000500,
        t=35,
        label="/checkout",
        rc="200",
        url=f"{host}/api/inventory/SKU-9001",
        method="POST",
        query_string='{"session":"SESS_889900","coupon":"SPRING2026","plan":"enterprise"}',
        request_header_raw=json_hdr,
        response_header_raw="HTTP/1.1 200 OK\nContent-Type: application/json\n",
        response_data='{"done":true}',
    )
    r2 = session.process_sample(s2)
    # Correlation dictionary deduplicated: NO duplicate extractor for SESS_889900
    assert r2.add_extractors == []
    assert len(session.correlations) == 1
    assert session.correlations[0].var_name == "dc_session_token"

    # Parameterized values detected separately (dp_coupon_code, dp_product_sku)
    param_fields = {p.field: p for p in session.parameters}
    assert set(param_fields) == {"dp_coupon_code", "dp_product_sku"}
    assert param_fields["dp_coupon_code"].run1_value == "SPRING2026"
    assert param_fields["dp_coupon_code"].used_in_requests == [1, 2]
    assert param_fields["dp_product_sku"].run1_value == "SKU-9001"
    assert param_fields["dp_product_sku"].used_in_requests == [1, 2]

    # Retroactive replacements emitted for s1 AND replacements emitted for s2
    assert any(
        rep.target_sample_id == "s1"
        and rep.is_parameter
        and rep.replacement == "${dp_coupon_code}"
        for rep in r2.replacements
    )
    assert any(
        rep.target_sample_id == "s1"
        and rep.is_parameter
        and rep.replacement == "${dp_product_sku}"
        for rep in r2.replacements
    )
    assert any(
        rep.target_sample_id == "s2"
        and not rep.is_parameter
        and rep.replacement == "${dc_session_token}"
        for rep in r2.replacements
    )
    assert '"couponCode":"${dp_coupon_code}"' in session.kept_requests[1].body
    assert '"productSku":"${dp_product_sku}"' in session.kept_requests[1].body
    assert session.kept_requests[2].path == "/api/inventory/${dp_product_sku}"
    # Low-signal "enterprise" from response history must NOT become a parameter
    assert '"plan":"enterprise"' in session.kept_requests[2].body

    # 3. GET /receipt reuses SPRING2026 under a different query key without duplicating parameter
    s3 = LiveSamplePayload(
        sample_id="s3",
        ts=1700000000700,
        t=20,
        label="/receipt",
        rc="200",
        url=f"{host}/api/receipt?promo=SPRING2026",
        method="GET",
        request_header_raw=json_hdr,
        response_header_raw="HTTP/1.1 200 OK\nContent-Type: application/json\n",
        response_data='{"ok":true}',
    )
    r3 = session.process_sample(s3)
    assert len(session.parameters) == 2
    assert any(
        rep.is_parameter and rep.replacement == "${dp_coupon_code}"
        for rep in r3.replacements
    )


def test_realtime_deduplicates_parameter_values_and_ignores_static_routes() -> None:
    session = RealTimeSession(CorrelateConfig.load())
    host = "https://shop.example.local"
    json_hdr = "Host: shop.example.local\nContent-Type: application/json\n"

    s0 = LiveSamplePayload(
        sample_id="r0",
        ts=1700000000000,
        t=20,
        label="/configuration/users",
        rc="200",
        url=f"{host}/api/v1/configuration/users",
        method="POST",
        query_string='{"username":"alice_99"}',
        request_header_raw=json_hdr,
        response_header_raw="HTTP/1.1 200 OK\nContent-Type: application/json\n",
        response_data='{"ok":true}',
    )
    s1 = LiveSamplePayload(
        sample_id="r1",
        ts=1700000000200,
        t=20,
        label="/configuration/roles",
        rc="200",
        url=f"{host}/api/v1/configuration/roles",
        method="POST",
        query_string='{"loginName":"alice_99"}',
        request_header_raw=json_hdr,
        response_header_raw="HTTP/1.1 200 OK\nContent-Type: application/json\n",
        response_data='{"ok":true}',
    )
    session.process_sample(s0)
    r1 = session.process_sample(s1)
    assert len(session.parameters) == 1
    assert session.parameters[0].field == "dp_username"
    assert session.parameters[0].used_in_requests == [0, 1]
    assert any(rep.replacement == "${dp_username}" and rep.is_parameter for rep in r1.replacements)
    assert session.kept_requests[0].path == "/api/v1/configuration/users"
    assert session.kept_requests[1].path == "/api/v1/configuration/roles"


def test_ndjson_worker_revert_correlation_clears_session_dictionary() -> None:
    commands = [
        {"type": "start_session"},
        {
            "type": "process_sample",
            "sample": {
                "sample_id": "v0",
                "ts": 1700000000000,
                "t": 20,
                "label": "/seed",
                "rc": "200",
                "url": "https://api.example.local/seed",
                "method": "GET",
                "request_header_raw": "Host: api.example.local\n",
                "response_header_raw": "HTTP/1.1 200 OK\nContent-Type: application/json\n",
                "response_data": '{"tok":"REV_TOK_1122"}',
            },
        },
        {
            "type": "process_sample",
            "sample": {
                "sample_id": "v1",
                "ts": 1700000000100,
                "t": 20,
                "label": "/use",
                "rc": "200",
                "url": "https://api.example.local/use",
                "method": "POST",
                "query_string": '{"tok":"REV_TOK_1122"}',
                "request_header_raw": "Host: api.example.local\nContent-Type: application/json\n",
                "response_header_raw": "HTTP/1.1 200 OK\nContent-Type: application/json\n",
                "response_data": '{"ok":true}',
            },
        },
        {"type": "revert_correlation", "correlation_id": "rt_corr_0"},
        {"type": "stop_session"},
        {"type": "shutdown"},
    ]
    in_buf = io.StringIO("\n".join(json.dumps(c) for c in commands) + "\n")
    out_buf = io.StringIO()
    run_ndjson_worker(stdin=in_buf, stdout=out_buf)
    frames = [json.loads(line) for line in out_buf.getvalue().splitlines() if line.strip()]
    reverted_frame = next(f for f in frames if f["type"] == "correlation_reverted")
    assert reverted_frame["reverted"] is True
    stopped_frame = next(f for f in frames if f["type"] == "session_stopped")
    assert stopped_frame["correlation_count"] == 0




