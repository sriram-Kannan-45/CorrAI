"""Milestone 3 tests: source finder, validated extractors, and parameterization."""

from __future__ import annotations

from pathlib import Path

from correlateiq.align import align_runs
from correlateiq.config import DiffConfig, FilterConfig
from correlateiq.diff import diff_aligned_pairs
from correlateiq.extractors import (
    apply_approved_correlations,
    build_and_validate_correlations,
    validate_extractor,
)
from correlateiq.filters import filter_requests
from correlateiq.ingest import parse_jtl
from correlateiq.model import CorrelationStatus, ExtractorType, Request
from correlateiq.parameterize import parameterize_requests, parse_inputs_csv
from correlateiq.rebuild import rebuild_requests
from correlateiq.source_finder import find_sources
from fixtures.generator import generate_standard_fixtures


def test_standard_flow_source_finder_extractors_and_parameterize(tmp_path: Path) -> None:
    paths = generate_standard_fixtures(tmp_path)
    cfg_f = FilterConfig()
    r1, _ = filter_requests(rebuild_requests(parse_jtl(paths["run1"]), 1), cfg_f)
    r2, _ = filter_requests(rebuild_requests(parse_jtl(paths["run2"]), 2), cfg_f)
    aligned = align_runs(r1, r2)
    assert aligned.passed is True

    user_inputs = parse_inputs_csv(paths["inputs"])
    raw_diffs = diff_aligned_pairs(
        aligned.pairs, DiffConfig(), user_inputs, apply_short_filter=False
    )
    diffs, sources = find_sources(raw_diffs, aligned.pairs, DiffConfig())
    assert len(sources) == 2

    correlations, correlated_r1 = build_and_validate_correlations(
        sources, diffs, aligned.pairs, r1, DiffConfig()
    )
    approved = [c for c in correlations if c.status == CorrelationStatus.APPROVED]
    assert len(approved) == 2

    by_var = {c.var_name: c for c in approved}
    assert "dc_csrf_token" in by_var
    csrf_corr = by_var["dc_csrf_token"]
    assert csrf_corr.extractor_type == ExtractorType.REGEX
    assert csrf_corr.source_request_index == 0
    assert csrf_corr.used_in_requests == [1]
    assert csrf_corr.validated is True
    assert csrf_corr.default_value == "NOT_FOUND_dc_csrf_token"

    assert "dc_order_id" in by_var
    order_corr = by_var["dc_order_id"]
    assert order_corr.extractor_type == ExtractorType.JSON
    assert order_corr.expression == "$.orderId"
    assert order_corr.source_request_index == 2
    assert order_corr.used_in_requests == [3]
    assert order_corr.validated is True

    # Parameterization
    params, final_r1, users_csv = parameterize_requests(correlated_r1, diffs, user_inputs)
    assert len(params) == 1
    assert params[0].field == "dp_username"
    assert "user=${dp_username}&csrf=${dc_csrf_token}" in final_r1[1].body
    assert final_r1[3].path == "/api/order/${dc_order_id}"
    assert "AB12" not in final_r1[1].body
    assert "501" not in final_r1[3].path
    assert "alice" not in final_r1[1].body
    assert users_csv.strip().splitlines() == ["dp_username", "alice", "bob"]


def test_nearest_earlier_response_wins_multi_source(tmp_path: Path) -> None:
    paths = generate_standard_fixtures(tmp_path)
    cfg_f = FilterConfig()
    r1, _ = filter_requests(rebuild_requests(parse_jtl(paths["multi_source_run1"]), 1), cfg_f)
    r2, _ = filter_requests(rebuild_requests(parse_jtl(paths["multi_source_run2"]), 2), cfg_f)
    aligned = align_runs(r1, r2)
    raw_diffs = diff_aligned_pairs(aligned.pairs, DiffConfig(), [], apply_short_filter=False)
    _diffs, sources = find_sources(raw_diffs, aligned.pairs, DiffConfig())

    assert len(sources) == 1
    # Request 0 is GET /seed, Request 1 is GET /refresh (nearest earlier!)
    assert sources[0].source_request_index == 1
    assert sources[0].json_path == "$.freshToken"


def test_short_coincidental_not_confirmed_is_ignored(tmp_path: Path) -> None:
    paths = generate_standard_fixtures(tmp_path)
    cfg_f = FilterConfig()
    r1, _ = filter_requests(
        rebuild_requests(parse_jtl(paths["short_coincidental_run1"]), 1), cfg_f
    )
    r2, _ = filter_requests(
        rebuild_requests(parse_jtl(paths["short_coincidental_run2"]), 2), cfg_f
    )
    aligned = align_runs(r1, r2)
    raw_diffs = diff_aligned_pairs(aligned.pairs, DiffConfig(), [], apply_short_filter=False)
    diffs, sources = find_sources(raw_diffs, aligned.pairs, DiffConfig(min_value_length=6))

    assert len(sources) == 0
    assert len(diffs) == 1
    assert diffs[0].ignored is True


def test_unvalidated_extractor_never_marked_approved() -> None:
    src1 = Request(index=0, run_id=1, response_data='{"token":"AAA111"}')
    src2 = Request(index=0, run_id=2, response_data='{"token":"BBB222"}')
    assert (
        validate_extractor(
            extractor_type=ExtractorType.JSON,
            expression="$.wrongField",
            match_number=1,
            scope_target="body",
            source_req1=src1,
            source_req2=src2,
            expected_run1="AAA111",
            expected_run2="BBB222",
        )
        is False
    )


def test_url_encoded_and_header_source_detection() -> None:
    from correlateiq.model import AlignmentPair

    s1 = Request(
        index=0,
        run_id=1,
        method="POST",
        path="/sso",
        response_headers={"Location": "https://app.test/cb?ticket=tk_run1_99"},
        response_data="",
    )
    u1 = Request(
        index=1,
        run_id=1,
        method="GET",
        path="/verify",
        query_params=[("ticket", "tk_run1_99")],
    )
    s2 = Request(
        index=0,
        run_id=2,
        method="POST",
        path="/sso",
        response_headers={"Location": "https://app.test/cb?ticket=tk_run2_88"},
        response_data="",
    )
    u2 = Request(
        index=1,
        run_id=2,
        method="GET",
        path="/verify",
        query_params=[("ticket", "tk_run2_88")],
    )
    pairs = [
        AlignmentPair(pair_index=0, run1_index=0, run2_index=0, run1_request=s1, run2_request=s2),
        AlignmentPair(pair_index=1, run1_index=1, run2_index=1, run1_request=u1, run2_request=u2),
    ]
    raw = diff_aligned_pairs(pairs, DiffConfig(), [], apply_short_filter=False)
    diffs, sources = find_sources(raw, pairs, DiffConfig())
    corrs, updated = build_and_validate_correlations(sources, diffs, pairs, [s1, u1])
    assert len(corrs) == 1
    assert corrs[0].scope_target == "headers"
    assert corrs[0].status == CorrelationStatus.APPROVED
    assert updated[1].query_params == [("ticket", "${dc_ticket}")]

    # Rejecting correlation leaves literal value intact when re-applying
    rejected = [corrs[0].model_copy(update={"status": CorrelationStatus.REJECTED})]
    reapplied = apply_approved_correlations(rejected, [s1, u1])
    assert reapplied[1].query_params == [("ticket", "tk_run1_99")]
