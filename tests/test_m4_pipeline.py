"""Milestone 4 tests: grouping, naming, JMX element templates, report, CLI, and acceptance."""

from __future__ import annotations

from pathlib import Path

from lxml import etree
from typer.testing import CliRunner

from correlateiq.cli import app
from correlateiq.config import CorrelateConfig
from correlateiq.grouping import group_transactions, validate_transaction_move
from correlateiq.jmx_writer import (
    build_constant_timer,
    build_cookie_manager,
    build_csv_data_set,
    build_header_manager,
    build_http_request_defaults,
    build_http_sampler,
    build_json_extractor,
    build_regex_extractor,
    build_response_assertion,
    build_summary_report,
    build_test_plan,
    build_thread_group,
    build_transaction_controller,
)
from correlateiq.model import (
    BodyType,
    Correlation,
    CorrelationStatus,
    ExtractorType,
    Parameter,
    Request,
)
from correlateiq.naming import Namer, RuleBasedNamer
from correlateiq.pipeline import PipelineError, run_pipeline
from fixtures.generator import generate_standard_fixtures


def test_namer_interface_and_rule_based_namer() -> None:
    namer: Namer = RuleBasedNamer()
    r_login = Request(index=0, method="GET", path="/login")
    r_search = Request(index=1, method="GET", path="/search/results")

    assert namer.name_transaction(1, r_login) == "T01_Login"
    assert namer.name_transaction(2, r_search) == "T02_SearchResults"
    assert namer.name_transaction(1, r_login, override_name="SignIn") == "T01_SignIn"
    assert namer.name_sampler(1, 1, r_login) == "T01_01_GET_/login"
    assert namer.name_extractor("DC_csrfToken") == "EX_DC_csrfToken"
    assert namer.name_assertion("Status_200") == "AS_Status_200"
    assert namer.name_csv("users.csv") == "CSV_users"
    assert namer.name_timer("Login") == "TM_Login_ThinkTime"


def test_jmx_element_templates_valid_xml() -> None:
    namer = RuleBasedNamer()
    cfg = CorrelateConfig()

    assert build_test_plan().tag == "TestPlan"
    req_def = build_http_request_defaults("https", "app.test", 8443)
    assert req_def.findtext("stringProp[@name='HTTPSampler.domain']") == "app.test"

    hm = build_header_manager({"X-Test": "1"})
    hdr_name = hm.find("collectionProp/elementProp/stringProp[@name='Header.name']")
    assert hdr_name is not None and hdr_name.text == "X-Test"

    cm = build_cookie_manager(True)
    assert cm.findtext("boolProp[@name='CookieManager.clearEachIteration']") == "true"

    from correlateiq.jmx_writer import build_cache_manager

    cache = build_cache_manager(True)
    assert cache.tag == "CacheManager"
    assert cache.findtext("boolProp[@name='clearEachIteration']") == "true"

    csv_el = build_csv_data_set(
        [Parameter(id="p1", field="DP_username", run1_value="a", run2_value="b")], cfg, namer
    )
    assert csv_el.findtext("stringProp[@name='variableNames']") == "DP_username"
    assert csv_el.findtext("stringProp[@name='filename']") == "data/users.csv"

    tg = build_thread_group()
    assert tg.get("testname") == "STR01"
    assert tg.findtext("stringProp[@name='ThreadGroup.num_threads']") == "${str_01_thread}"
    assert tg.findtext("stringProp[@name='ThreadGroup.ramp_time']") == "${dp_rampup}"
    assert (
        tg.findtext(
            "elementProp[@name='ThreadGroup.main_controller']/stringProp[@name='LoopController.loops']"
        )
        == "${str_01_iteration}"
    )

    tc = build_transaction_controller("T01_Login", True)
    assert tc.findtext("boolProp[@name='TransactionController.parent']") == "true"

    sampler_json = build_http_sampler(
        Request(
            index=0,
            method="POST",
            protocol="https",
            host="app.test",
            path="/api/order",
            body='{"item":"x"}',
            body_type=BodyType.JSON,
        ),
        "TC02_01_POST_/api/order",
        default_protocol="https",
        default_host="app.test",
        default_port=None,
    )
    assert sampler_json.findtext("boolProp[@name='HTTPSampler.postBodyRaw']") == "true"
    assert not sampler_json.findtext("stringProp[@name='HTTPSampler.domain']")

    rx = build_regex_extractor(
        Correlation(
            id="c1",
            var_name="csrfToken",
            extractor_type=ExtractorType.REGEX,
            expression='name="csrf" value="([^"]+)"',
            default_value="NOT_FOUND_csrfToken",
        ),
        namer,
    )
    assert rx.findtext("stringProp[@name='RegexExtractor.refname']") == "csrfToken"

    jx = build_json_extractor(
        Correlation(
            id="c2",
            var_name="orderId",
            extractor_type=ExtractorType.JSON,
            expression="$.orderId",
            default_value="NOT_FOUND_orderId",
        ),
        namer,
    )
    assert jx.findtext("stringProp[@name='JSONPostProcessor.jsonPathExprs']") == "$.orderId"

    ras = build_response_assertion(
        Request(index=0, status_code="200", response_data='{"status":"ok"}'), namer
    )
    assert len(ras) == 2
    assert ras[0].findtext("collectionProp[@name='Asserion.test_strings']/stringProp") == "200"

    tm = build_constant_timer(1500, "Login", namer)
    assert tm.findtext("stringProp[@name='ConstantTimer.delay']") == "1500"
    assert build_summary_report().get("guiclass") == "SummaryReport"


def test_full_pipeline_acceptance_and_no_dynamic_literals(tmp_path: Path) -> None:
    paths = generate_standard_fixtures(tmp_path)
    result = run_pipeline(
        paths["run1"],
        paths["run2"],
        inputs_path=paths["inputs"],
        config=CorrelateConfig.load(),
    )

    assert len(result.run1_kept) == 4
    assert len(result.filtered_run1) == 4
    assert [t.name for t in result.transactions] == ["T01_Login", "T02_ApiOrder"]
    assert result.transactions[0].request_indices == [0, 1]
    assert result.transactions[1].request_indices == [2, 3]

    # Parse generated JMX as valid XML and check structural integrity
    root = etree.fromstring(result.jmx_xml.encode("utf-8"))
    assert root.tag == "jmeterTestPlan"
    assert root.get("jmeter") == "5.6.3"

    assert len(root.xpath(".//TransactionController")) == 2
    assert len(root.xpath(".//HTTPSamplerProxy")) == 4
    assert len(root.xpath(".//RegexExtractor")) == 1
    assert len(root.xpath(".//JSONPostProcessor")) == 1
    assert len(root.xpath(".//CSVDataSet")) == 1
    assert len(root.xpath(".//CacheManager")) == 1
    assert len(root.xpath(".//CookieManager")) == 1
    assert len(root.xpath(".//ResultCollector")) == 1
    assert root.find(".//ThreadGroup").get("testname") == "STR01"

    # CSV mode keeps DP_username out of TestPlan UDV, while keeping ThreadGroup control vars
    udv_names = root.xpath(
        ".//TestPlan/elementProp[@name='TestPlan.user_defined_variables']//elementProp[@elementType='Argument']/stringProp[@name='Argument.name']/text()"
    )
    assert udv_names == ["str_01_thread", "str_01_iteration", "dp_rampup"]

    # Confirm extractors sit under the right samplers (before first use)
    samplers = root.xpath(".//HTTPSamplerProxy")
    assert samplers[0].get("testname") == "T01_01_GET_/login"
    # No hard-coded dynamic or user input values remain literally in the JMX!
    for forbidden in ("AB12", "ZX99", "501", "777", "alice", "bob"):
        assert forbidden not in result.jmx_xml, f"Found unparameterized literal: {forbidden}"

    assert "${DC_csrfToken}" in result.jmx_xml
    assert "${DC_orderId}" in result.jmx_xml
    assert "${DP_username}" in result.jmx_xml
    assert result.users_csv.strip().splitlines() == ["DP_username", "alice", "bob"]

    # Sensitive masking in reports
    assert "AB12" not in result.report_html
    assert "AB12" not in result.report_csv


def test_transaction_move_blocks_invalid_dependency_order() -> None:
    reqs = [
        Request(index=0, method="GET", path="/login", response_content_type="text/html"),
        Request(index=1, method="POST", path="/login", think_time_ms=500),
        Request(index=2, method="POST", path="/api/order", think_time_ms=4000),
    ]
    corrs = [
        Correlation(
            id="c1",
            var_name="csrfToken",
            source_request_index=0,
            used_in_requests=[1],
            status=CorrelationStatus.APPROVED,
        )
    ]
    txs = group_transactions(reqs, corrs)
    assert len(txs) == 2

    # Moving GET /login (source 0) after POST /login (into tx_02) must fail!
    ok, msg, _ = validate_transaction_move(txs, corrs, 0, "tx_02")
    assert ok is False
    assert "csrfToken" in msg


def test_cli_run_and_mismatched_failure(tmp_path: Path) -> None:
    paths = generate_standard_fixtures(tmp_path)
    out_dir = tmp_path / "out"
    runner = CliRunner()

    res = runner.invoke(
        app,
        [
            "run",
            "--run1",
            str(paths["run1"]),
            "--run2",
            str(paths["run2"]),
            "--inputs",
            str(paths["inputs"]),
            "--out",
            str(out_dir),
        ],
    )
    assert res.exit_code == 0
    assert (out_dir / "enhanced script" / "final.jmx").exists()
    assert (out_dir / "enhanced script" / "data" / "users.csv").exists()
    assert (out_dir / "log" / "run1.xml").exists()
    assert (out_dir / "log" / "run2.xml").exists()
    assert (out_dir / "report.html").exists()
    assert (out_dir / "report.csv").exists()

    # Mismatched pipeline raises PipelineError
    try:
        run_pipeline(paths["mismatched_run1"], paths["mismatched_run2"])
        raise AssertionError("Expected PipelineError on mismatched flows")
    except PipelineError as exc:
        assert "below threshold" in str(exc)


def test_udv_parameterization_mode_populates_test_plan_variables(tmp_path: Path) -> None:
    paths = generate_standard_fixtures(tmp_path)
    cfg = CorrelateConfig.load(overrides={"parameterization": {"mode": "udv"}})
    result = run_pipeline(
        paths["run1"],
        paths["run2"],
        inputs_path=paths["inputs"],
        config=cfg,
    )
    root = etree.fromstring(result.jmx_xml.encode("utf-8"))
    assert len(root.xpath(".//CSVDataSet")) == 0
    udv_args = root.xpath(
        ".//TestPlan/elementProp[@name='TestPlan.user_defined_variables']//elementProp[@elementType='Argument']"
    )
    names = [a.findtext("stringProp[@name='Argument.name']") for a in udv_args]
    values = {
        a.findtext("stringProp[@name='Argument.name']"): a.findtext(
            "stringProp[@name='Argument.value']"
        )
        for a in udv_args
    }
    assert names == ["str_01_thread", "str_01_iteration", "dp_rampup", "DP_username"]
    assert values["DP_username"] == "alice"
    assert values["str_01_thread"] == "1"
    assert "${DP_username}" in result.jmx_xml


def _sample_recorded_jmx() -> str:
    return """<?xml version="1.0" encoding="UTF-8"?>
<jmeterTestPlan version="1.2" properties="5.0" jmeter="5.6.3">
  <hashTree>
    <TestPlan testname="Recorded Plan" enabled="true"/>
    <hashTree>
      <ThreadGroup testname="Thread Group" enabled="true"/>
      <hashTree>
        <RecordingController testname="Recording Controller" enabled="true"/>
        <hashTree>
          <TransactionController testname="T01_OpenLogin" enabled="true"/>
          <hashTree>
            <HTTPSamplerProxy testname="get_login" enabled="true">
              <stringProp name="HTTPSampler.method">GET</stringProp>
              <stringProp name="HTTPSampler.path">/login</stringProp>
            </HTTPSamplerProxy>
            <hashTree/>
            <HTTPSamplerProxy testname="site_css" enabled="true">
              <stringProp name="HTTPSampler.method">GET</stringProp>
              <stringProp name="HTTPSampler.path">/static/site.css</stringProp>
            </HTTPSamplerProxy>
            <hashTree/>
          </hashTree>
          <TransactionController testname="T02_SubmitCredentials" enabled="true"/>
          <hashTree>
            <HTTPSamplerProxy testname="post_login" enabled="true">
              <stringProp name="HTTPSampler.method">POST</stringProp>
              <stringProp name="HTTPSampler.path">/login?ref=nav</stringProp>
            </HTTPSamplerProxy>
            <hashTree/>
          </hashTree>
          <TransactionController testname="T03_PlaceAndViewOrder" enabled="true"/>
          <hashTree>
            <HTTPSamplerProxy testname="create_order" enabled="true">
              <stringProp name="HTTPSampler.method">POST</stringProp>
              <stringProp name="HTTPSampler.path">https://shop.local/api/order</stringProp>
            </HTTPSamplerProxy>
            <hashTree/>
            <HTTPSamplerProxy testname="view_order" enabled="true">
              <stringProp name="HTTPSampler.method">GET</stringProp>
              <stringProp name="HTTPSampler.path">/api/order/999</stringProp>
            </HTTPSamplerProxy>
            <hashTree/>
            <HTTPSamplerProxy testname="disabled_step" enabled="false">
              <stringProp name="HTTPSampler.method">GET</stringProp>
              <stringProp name="HTTPSampler.path">/disabled</stringProp>
            </HTTPSamplerProxy>
            <hashTree/>
          </hashTree>
        </hashTree>
      </hashTree>
    </hashTree>
  </hashTree>
</jmeterTestPlan>
"""


def test_recorded_jmx_maps_apis_to_transaction_controllers(tmp_path: Path) -> None:
    paths = generate_standard_fixtures(tmp_path)
    rec_jmx = tmp_path / "recorded.jmx"
    rec_jmx.write_text(_sample_recorded_jmx(), encoding="utf-8")

    result = run_pipeline(
        paths["run1"],
        paths["run2"],
        inputs_path=paths["inputs"],
        recorded_jmx_path=rec_jmx,
    )
    assert [(tx.name, tx.request_indices) for tx in result.transactions] == [
        ("T01_OpenLogin", [0]),
        ("T02_SubmitCredentials", [1]),
        ("T03_PlaceAndViewOrder", [2, 3]),
    ]
    assert result.metadata["recorded_jmx_matched"] == 4
    root = etree.fromstring(result.jmx_xml.encode("utf-8"))
    tc_names = [el.get("testname") for el in root.xpath(".//TransactionController")]
    assert tc_names == ["T01_OpenLogin", "T02_SubmitCredentials", "T03_PlaceAndViewOrder"]
    assert "${DC_csrfToken}" in result.jmx_xml
    assert "${DC_orderId}" in result.jmx_xml
    assert "${DP_username}" in result.jmx_xml

    # CLI `--jmx` also writes `recorded script/recorded.jmx`
    out_dir = tmp_path / "cli_out"
    res = CliRunner().invoke(
        app,
        [
            "run",
            "--run1",
            str(paths["run1"]),
            "--run2",
            str(paths["run2"]),
            "--inputs",
            str(paths["inputs"]),
            "--jmx",
            str(rec_jmx),
            "--out",
            str(out_dir),
        ],
    )
    assert res.exit_code == 0
    assert (out_dir / "recorded script" / "recorded.jmx").exists()
