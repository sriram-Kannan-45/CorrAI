"""Milestone 1 tests: config, fixture generator, streaming ingestion, and readiness checks."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from correlateiq.cli import app
from correlateiq.config import load_config
from correlateiq.ingest import check_readiness, detect_jtl_format, iter_samples, parse_jtl
from correlateiq.model import FileFormat, ReadinessMode
from fixtures.generator import generate_standard_fixtures


def test_default_config_loads() -> None:
    cfg = load_config()
    assert cfg.alignment.min_confidence == 0.8
    assert cfg.diff.min_value_length == 6
    assert cfg.grouping.think_time_gap_ms == 3000
    assert cfg.jmx.jmeter_version == "5.6.3"
    assert cfg.ingestion.max_file_size_mb == 500
    assert cfg.reporting.mask_sensitive is True


def test_config_overrides(tmp_path: Path) -> None:
    custom = tmp_path / "custom.yaml"
    custom.write_text("alignment:\n  min_confidence: 0.9\n", encoding="utf-8")
    cfg = load_config(custom, overrides={"grouping": {"think_time_gap_ms": 5000}})
    assert cfg.alignment.min_confidence == 0.9
    assert cfg.grouping.think_time_gap_ms == 5000


def test_positive_fixtures_pass_readiness_and_stream(tmp_path: Path) -> None:
    paths = generate_standard_fixtures(tmp_path)
    r1 = check_readiness(paths["run1"])
    r2 = check_readiness(paths["run2"])

    assert r1.mode == ReadinessMode.FULL
    assert r1.detected_format == FileFormat.XML
    assert r1.sample_count == 8
    assert r1.subresult_count == 1
    assert r1.has_response_data is True
    assert r1.has_request_headers is True
    assert r1.has_response_headers is True
    assert r1.has_url is True
    assert r1.has_sampler_data is True

    assert r2.mode == ReadinessMode.FULL
    assert r2.sample_count == 8

    samples = list(iter_samples(paths["run1"]))
    assert len(samples) == 8
    assert len(parse_jtl(paths["run1"])) == 8
    assert samples[0].label == "/login"
    assert len(samples[0].subresults) == 1
    assert samples[0].subresults[0].url.endswith("/static/login.css")
    assert "csrf" in samples[0].response_data
    assert samples[5].query_string == "user=alice&csrf=AB12"


def test_missing_bodies_rejected_with_guidance(tmp_path: Path) -> None:
    paths = generate_standard_fixtures(tmp_path)
    report = check_readiness(paths["negative_no_response_data"])
    assert report.mode == ReadinessMode.REJECT
    assert report.detected_format == FileFormat.XML
    assert "responseData" in report.missing_fields
    assert "jmeter.save.saveservice.response_data=true" in report.recommended_properties
    assert "jmeter.save.saveservice.output_format=xml" in report.recommended_properties


def test_missing_headers_rejected_with_guidance(tmp_path: Path) -> None:
    paths = generate_standard_fixtures(tmp_path)
    report = check_readiness(paths["negative_no_headers"])
    assert report.mode == ReadinessMode.REJECT
    assert "requestHeader" in report.missing_fields
    assert "responseHeader" in report.missing_fields


def test_csv_jtl_rejected_regardless_of_extension(tmp_path: Path) -> None:
    paths = generate_standard_fixtures(tmp_path)
    disguised = tmp_path / "disguised.xml"
    disguised.write_text(paths["negative_csv"].read_text(encoding="utf-8"), encoding="utf-8")

    assert detect_jtl_format(disguised) == FileFormat.CSV
    report = check_readiness(disguised)
    assert report.mode == ReadinessMode.REJECT
    assert report.detected_format == FileFormat.CSV
    assert "CSV JTL" in report.reasons[0]
    assert "jmeter.save.saveservice.output_format=xml" in report.recommended_properties


def test_cli_check_command(tmp_path: Path) -> None:
    paths = generate_standard_fixtures(tmp_path)
    runner = CliRunner()

    ok_res = runner.invoke(app, ["check", str(paths["run1"])])
    assert ok_res.exit_code == 0
    assert "Mode: FULL" in ok_res.stdout

    bad_res = runner.invoke(app, ["check", str(paths["negative_csv"])])
    assert bad_res.exit_code == 1
    assert "Mode: REJECT" in bad_res.stdout
    assert "jmeter.save.saveservice.output_format=xml" in bad_res.stdout
