"""Milestone 2 tests: rebuild, filters, alignment, and diff/classification."""

from __future__ import annotations

from pathlib import Path

from correlateiq.align import align_runs, normalize_path
from correlateiq.config import AlignmentConfig, DiffConfig, FilterConfig
from correlateiq.diff import diff_aligned_pairs
from correlateiq.filters import filter_requests
from correlateiq.ingest import parse_jtl
from correlateiq.model import BodyType, DiffClassification, UserInputRow
from correlateiq.rebuild import extract_common_defaults, rebuild_requests
from fixtures.generator import SyntheticRunSpec, build_standard_flow_jtl, generate_standard_fixtures


def test_rebuild_drops_subresults_strips_managed_headers_and_computes_think_time(
    tmp_path: Path,
) -> None:
    paths = generate_standard_fixtures(tmp_path)
    samples = parse_jtl(paths["run1"])
    rebuilt = rebuild_requests(samples, run_id=1)

    # Embedded subresult on GET /login is dropped; 8 top-level samples remain before filtering
    assert len(rebuilt) == 8
    assert rebuilt[0].path == "/login"
    assert rebuilt[0].think_time_ms == 0
    # Managed headers removed
    for req in rebuilt:
        lower_keys = {k.lower() for k in req.request_headers}
        assert "cookie" not in lower_keys
        assert "host" not in lower_keys
        assert "content-length" not in lower_keys
        assert "connection" not in lower_keys

    post_login = rebuilt[5]
    assert post_login.method == "POST"
    assert post_login.body_type == BodyType.FORM_URLENCODED
    assert ("user", "alice") in post_login.form_params
    assert ("csrf", "AB12") in post_login.form_params

    post_order = rebuilt[6]
    assert post_order.body_type == BodyType.JSON
    # ts+5500 minus (ts+1400 + 90) = 4010 ms
    assert post_order.think_time_ms == 4010


def test_rebuild_collapses_redirect_chain() -> None:
    from correlateiq.model import Sample

    s1 = Sample(
        index=0,
        ts=1000,
        t=30,
        label="POST /sso",
        rc="302",
        rm="Found",
        url="https://app.example.com/sso",
        method="POST",
        query_string="code=abc",
        request_header_raw="Host: app.example.com\nContent-Type: application/x-www-form-urlencoded",
        response_header_raw="HTTP/1.1 302 Found\nLocation: /home\nSet-Cookie: sid=123",
        response_data="",
        subresults=[
            Sample(
                index=0,
                ts=1000,
                t=10,
                rc="302",
                url="https://app.example.com/sso",
                method="POST",
                response_header_raw="HTTP/1.1 302 Found\nLocation: /home",
            ),
            Sample(
                index=1,
                ts=1012,
                t=18,
                rc="200",
                url="https://app.example.com/home",
                method="GET",
                response_header_raw="HTTP/1.1 200 OK\nContent-Type: text/html",
                response_data="<html>Welcome</html>",
            ),
        ],
    )
    rebuilt = rebuild_requests([s1], run_id=1)
    assert len(rebuilt) == 1
    assert rebuilt[0].is_redirect_chain is True
    assert rebuilt[0].url if hasattr(rebuilt[0], "url") else rebuilt[0].path == "/sso"
    assert rebuilt[0].method == "POST"
    assert "Welcome" in rebuilt[0].response_data
    assert "Location" in rebuilt[0].response_headers


def test_filters_remove_static_and_third_party_and_extract_defaults(tmp_path: Path) -> None:
    paths = generate_standard_fixtures(tmp_path)
    rebuilt = rebuild_requests(parse_jtl(paths["run1"]), run_id=1)
    kept, removed = filter_requests(rebuilt, FilterConfig())

    assert len(kept) == 4
    assert [f"{r.method} {r.path}" for r in kept] == [
        "GET /login",
        "POST /login",
        "POST /api/order",
        "GET /api/order/501",
    ]
    assert len(removed) == 4
    rules = {item.rule for item in removed}
    assert any("exclude_extensions:.css" in r for r in rules)
    assert any("exclude_extensions:.js" in r for r in rules)
    assert any("exclude_extensions:.png" in r for r in rules)
    assert any("google-analytics.com" in r for r in rules)

    common_hdrs, proto, host, port, updated = extract_common_defaults(kept)
    assert proto == "http"
    assert host == "app.example.local"
    assert port == 8080
    assert common_hdrs.get("X-App-Client") == "web-ui"
    assert "X-App-Client" not in updated[0].request_headers


def test_alignment_passes_on_standard_and_rejects_mismatched(tmp_path: Path) -> None:
    paths = generate_standard_fixtures(tmp_path)
    cfg_f = FilterConfig()
    r1, _ = filter_requests(rebuild_requests(parse_jtl(paths["run1"]), 1), cfg_f)
    r2, _ = filter_requests(rebuild_requests(parse_jtl(paths["run2"]), 2), cfg_f)

    assert normalize_path("/api/order/501") == "/api/order/{num}"
    res = align_runs(r1, r2, AlignmentConfig(min_confidence=0.8))
    assert res.passed is True
    assert res.overall_confidence == 1.0
    assert len(res.pairs) == 4

    # Mismatched flows must stop below threshold
    m1, _ = filter_requests(rebuild_requests(parse_jtl(paths["mismatched_run1"]), 1), cfg_f)
    m2, _ = filter_requests(rebuild_requests(parse_jtl(paths["mismatched_run2"]), 2), cfg_f)
    bad = align_runs(m1, m2, AlignmentConfig(min_confidence=0.8))
    assert bad.passed is False
    assert bad.overall_confidence < 0.8
    assert "cleaner second run" in bad.message


def test_alignment_handles_reordered_concurrent_api_calls() -> None:
    from correlateiq.model import Request

    r1 = [
        Request(index=0, run_id=1, method="GET", path="/login"),
        Request(index=1, run_id=1, method="GET", path="/api/a"),
        Request(index=2, run_id=1, method="GET", path="/api/b"),
        Request(index=3, run_id=1, method="GET", path="/api/c"),
        Request(index=4, run_id=1, method="GET", path="/logout"),
    ]
    r2 = [
        Request(index=0, run_id=2, method="GET", path="/login"),
        Request(index=1, run_id=2, method="GET", path="/api/c"),
        Request(index=2, run_id=2, method="GET", path="/api/b"),
        Request(index=3, run_id=2, method="GET", path="/api/a"),
        Request(index=4, run_id=2, method="GET", path="/logout"),
    ]
    res = align_runs(r1, r2, AlignmentConfig(min_confidence=0.8))
    assert res.passed is True
    assert res.overall_confidence >= 0.9
    assert not res.unmatched_run1
    assert not res.unmatched_run2


def test_rebuild_skips_empty_url_non_http_samples() -> None:
    from correlateiq.model import Sample

    samples = [
        Sample(
            index=0,
            tag="httpSample",
            ts=1000,
            t=20,
            label="/login",
            rc="200",
            url="https://app.test/login",
            method="GET",
        ),
        Sample(
            index=1,
            tag="sample",
            ts=1100,
            t=0,
            label="claude.ai:443",
            rc="",
            hostname="SR",
            url="",
            method="",
        ),
    ]
    rebuilt = rebuild_requests(samples, run_id=1)
    assert len(rebuilt) == 1
    assert rebuilt[0].path == "/login"


def test_diff_handles_xml_body_and_ignores_volatile_cache_headers() -> None:
    from correlateiq.model import AlignmentPair, Request

    r1 = Request(
        index=0,
        run_id=1,
        method="POST",
        path="/soap",
        body='<Envelope><SessionToken>tok_xml_1111</SessionToken><User>alice</User></Envelope>',
        body_type=BodyType.XML,
        request_headers={"If-None-Match": '"etag-r1-1111"', "X-Custom": "hdr_val_111"},
    )
    r2 = Request(
        index=0,
        run_id=2,
        method="POST",
        path="/soap",
        body='<Envelope><SessionToken>tok_xml_2222</SessionToken><User>alice</User></Envelope>',
        body_type=BodyType.XML,
        request_headers={"If-None-Match": '"etag-r2-2222"', "X-Custom": "hdr_val_222"},
    )
    pair = AlignmentPair(pair_index=0, run1_index=0, run2_index=0, run1_request=r1, run2_request=r2)
    diffs = diff_aligned_pairs([pair], DiffConfig(), [])
    fields = {d.field_name for d in diffs}
    assert "SessionToken" in fields
    assert "X-Custom" in fields
    assert "If-None-Match" not in fields


def test_alignment_rejects_domain_mismatch_and_allows_extra_secondary_host() -> None:
    from correlateiq.model import Request

    # 1. Domain mismatch must trigger failure
    a1 = [Request(index=0, run_id=1, method="GET", host="app-one.com", path="/login")]
    a2 = [Request(index=0, run_id=2, method="GET", host="app-two.com", path="/login")]
    mismatch = align_runs(a1, a2, AlignmentConfig(min_confidence=0.8))
    assert mismatch.passed is False
    assert "domain mismatch" in mismatch.message.lower()

    # 2. Same primary domain, extra calls from secondary host in Run 1 only -> must pass
    b1 = [
        Request(index=0, run_id=1, method="GET", host="www.demoblaze.com", path="/index.html"),
        Request(index=1, run_id=1, method="GET", host="www.demoblaze.com", path="/cart.html"),
        Request(index=2, run_id=1, method="GET", host="cdn-extra.other.net", path="/widget"),
        Request(index=3, run_id=1, method="GET", host="cdn-extra.other.net", path="/ping"),
    ]
    b2 = [
        Request(index=0, run_id=2, method="GET", host="www.demoblaze.com", path="/index.html"),
        Request(index=1, run_id=2, method="GET", host="www.demoblaze.com", path="/cart.html"),
    ]
    ok = align_runs(b1, b2, AlignmentConfig(min_confidence=0.8))
    assert ok.passed is True
    assert ok.overall_confidence == 1.0


def test_diff_and_classification_handles_user_input_client_gen_and_short(tmp_path: Path) -> None:
    paths = generate_standard_fixtures(tmp_path)
    cfg_f = FilterConfig()
    r1, _ = filter_requests(rebuild_requests(parse_jtl(paths["run1"]), 1), cfg_f)
    r2, _ = filter_requests(rebuild_requests(parse_jtl(paths["run2"]), 2), cfg_f)
    aligned = align_runs(r1, r2)

    inputs = [
        UserInputRow(
            field="username", run1_value="alice", run2_value="bob", where_used="POST /login"
        )
    ]
    diffs = diff_aligned_pairs(
        aligned.pairs, DiffConfig(), inputs, apply_short_filter=False
    )

    by_field = {d.field_name: d for d in diffs}
    assert by_field["username"].classification == DiffClassification.USER_INPUT
    assert by_field["csrf"].run1_value == "AB12"
    assert by_field["csrf"].run2_value == "ZX99"
    assert by_field["orderId"].run1_value == "501"
    assert by_field["orderId"].run2_value == "777"

    # Short coincidental fixture gets ignored when apply_short_filter=True
    s1, _ = filter_requests(
        rebuild_requests(parse_jtl(paths["short_coincidental_run1"]), 1), cfg_f
    )
    s2, _ = filter_requests(
        rebuild_requests(parse_jtl(paths["short_coincidental_run2"]), 2), cfg_f
    )
    s_aligned = align_runs(s1, s2)
    s_diffs = diff_aligned_pairs(s_aligned.pairs, DiffConfig(min_value_length=6), [])
    assert len(s_diffs) == 1
    assert s_diffs[0].ignored is True


def test_diff_detects_client_generated_epoch_and_uuid() -> None:
    from correlateiq.model import AlignmentPair, Request

    r1 = Request(
        index=0,
        run_id=1,
        method="GET",
        path="/events",
        query_params=[("ts", "1700000000123"), ("rid", "550e8400-e29b-41d4-a716-446655440000")],
    )
    r2 = Request(
        index=0,
        run_id=2,
        method="GET",
        path="/events",
        query_params=[("ts", "1700003600456"), ("rid", "6ba7b810-9dad-11d1-80b4-00c04fd430c8")],
    )
    pair = AlignmentPair(pair_index=0, run1_index=0, run2_index=0, run1_request=r1, run2_request=r2)
    diffs = diff_aligned_pairs([pair], DiffConfig(), [])
    assert len(diffs) == 2
    assert diffs[0].classification == DiffClassification.CLIENT_GENERATED
    assert diffs[0].suggested_function == "${__time(,)}"
    assert diffs[1].classification == DiffClassification.CLIENT_GENERATED
    assert diffs[1].suggested_function == "${__UUID()}"
    assert build_standard_flow_jtl(SyntheticRunSpec("a", "b", "1")) != ""
