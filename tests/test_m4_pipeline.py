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
    r_demo = Request(index=2, method="POST", path="/api/demo")

    assert namer.name_transaction(1, r_login) == "T01_Login"
    assert namer.name_transaction(2, r_search) == "T02_SearchResults"
    assert namer.name_transaction(1, r_login, override_name="SignIn") == "T01_SignIn"
    assert namer.name_sampler(1, 1, r_login) == "SCR01_T01_R01_login"
    assert namer.name_sampler(1, 1, r_demo) == "SCR01_T01_R01_api/demo"
    assert namer.name_extractor("dc_csrf_token") == "EX_dc_csrf_token"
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
        [Parameter(id="p1", field="dp_username", run1_value="a", run2_value="b")], cfg, namer
    )
    assert csv_el.findtext("stringProp[@name='variableNames']") == "dp_username"
    assert csv_el.findtext("stringProp[@name='filename']") == "${dp_filepath}/data/users.csv"

    custom_csv_cfg = CorrelateConfig.load(
        overrides={"parameterization": {"csv_filename": "data/user.csv"}}
    )
    custom_csv_el = build_csv_data_set(
        [Parameter(id="p1", field="dp_username", run1_value="a", run2_value="b")],
        custom_csv_cfg,
        namer,
    )
    assert custom_csv_el.findtext("stringProp[@name='filename']") == "${dp_filepath}/data/user.csv"

    tg = build_thread_group()
    assert tg.get("testname") == "SCR01"
    assert tg.findtext("stringProp[@name='ThreadGroup.num_threads']") == "${SCR01_thread}"
    assert tg.findtext("stringProp[@name='ThreadGroup.ramp_time']") == "${dp_rampup}"
    assert (
        tg.findtext(
            "elementProp[@name='ThreadGroup.main_controller']/stringProp[@name='LoopController.loops']"
        )
        == "${SCR01_iteration}"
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
    assert len(ras) == 1
    assert ras[0].findtext("stringProp[@name='Assertion.test_field']") == "Assertion.response_data"
    assert ras[0].findtext("collectionProp[@name='Asserion.test_strings']/stringProp") == '"status"'
    assert ras[0].findtext("stringProp[@name='Assertion.custom_message']") == (
        'Expected to contain "status" || ${__threadGroupName()} || ${__samplerName()} '
        "|| ${__BeanShell(vars.getIteration();,)}"
    )
    ras_with_user = build_response_assertion(
        Request(index=0, status_code="200", response_data="<title>Sunline BDS System</title>"),
        namer,
        username_var="dp_username",
    )
    assert len(ras_with_user) == 1
    assert ras_with_user[0].findtext("stringProp[@name='Assertion.custom_message']") == (
        'Expected to contain "<title>Sunline BDS System</title>" || ${dp_username} '
        "|| ${__threadGroupName()} || ${__samplerName()} || ${__BeanShell(vars.getIteration();,)}"
    )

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
    assert root.find(".//ThreadGroup").get("testname") == "SCR01"

    # CSV mode keeps dp_username out of TestPlan UDV, while keeping ThreadGroup & filepath UDVs
    udv_args = root.xpath(
        ".//TestPlan/elementProp[@name='TestPlan.user_defined_variables']//elementProp[@elementType='Argument']"
    )
    udv_names = [a.findtext("stringProp[@name='Argument.name']") for a in udv_args]
    udv_values = {
        a.findtext("stringProp[@name='Argument.name']"): a.findtext(
            "stringProp[@name='Argument.value']"
        )
        for a in udv_args
    }
    assert udv_names == [
        "SCR01_thread",
        "SCR01_iteration",
        "dp_rampup",
        "dp_protocol",
        "dp_host",
        "dp_port",
        "dp_filepath",
    ]
    assert udv_values["SCR01_thread"] == "1"
    assert udv_values["SCR01_iteration"] == "1"
    assert udv_values["dp_rampup"] == "1"
    assert udv_values["dp_protocol"] == "http"
    assert udv_values["dp_host"] == "app.example.local"
    assert udv_values["dp_port"] == "8080"
    assert udv_values["dp_filepath"] == (
        "${__BeanShell(import org.apache.jmeter.services.FileServer; "
        "FileServer.getFileServer().getBaseDir();)}"
    )
    req_def = root.find(".//ConfigTestElement[@testname='HTTP Request Defaults']")
    assert req_def is not None
    assert req_def.findtext("stringProp[@name='HTTPSampler.protocol']") == "${dp_protocol}"
    assert req_def.findtext("stringProp[@name='HTTPSampler.domain']") == "${dp_host}"
    assert req_def.findtext("stringProp[@name='HTTPSampler.port']") == "${dp_port}"

    rx_comment = root.findtext(".//RegexExtractor/stringProp[@name='TestPlan.comments']")
    assert rx_comment is not None
    assert "Match No.: 1" in rx_comment and "Match Count: 1" in rx_comment
    jx_comment = root.findtext(".//JSONPostProcessor/stringProp[@name='TestPlan.comments']")
    assert jx_comment is not None and "Match Count: 1" in jx_comment

    # Confirm extractors sit under the right samplers (before first use)
    samplers = root.xpath(".//HTTPSamplerProxy")
    assert samplers[0].get("testname") == "SCR01_T01_R01_login"
    # No hard-coded dynamic or user input values remain literally in the JMX!
    for forbidden in ("AB12", "ZX99", "501", "777", "alice", "bob"):
        assert forbidden not in result.jmx_xml, f"Found unparameterized literal: {forbidden}"

    assert "${dc_csrf_token}" in result.jmx_xml
    assert "${dc_order_id}" in result.jmx_xml
    assert "${dp_username}" in result.jmx_xml
    assert result.users_csv.strip().splitlines() == ["dp_username", "alice", "bob"]
    assert "Assertion.response_code" not in result.jmx_xml
    assert "AS_Status_" not in result.jmx_xml
    custom_msgs = root.xpath(
        ".//ResponseAssertion//stringProp[@name='Assertion.custom_message']/text()"
    )
    assert (
        'Expected to contain "<title>Login</title>" || ${dp_username} || ${__threadGroupName()} '
        "|| ${__samplerName()} || ${__BeanShell(vars.getIteration();,)}"
    ) in custom_msgs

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
    assert names == [
        "SCR01_thread",
        "SCR01_iteration",
        "dp_rampup",
        "dp_protocol",
        "dp_host",
        "dp_port",
        "dp_filepath",
        "dp_username",
    ]
    assert values["dp_username"] == "alice"
    assert values["SCR01_thread"] == "1"
    assert values["SCR01_iteration"] == "1"
    assert values["dp_rampup"] == "1"
    assert "${dp_username}" in result.jmx_xml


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
    assert "${dc_csrf_token}" in result.jmx_xml
    assert "${dc_order_id}" in result.jmx_xml
    assert "${dp_username}" in result.jmx_xml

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


def _wrap_json_login_jtl(username: str, password_b64: str) -> str:
    body = f'{{"username":"{username}","password":"{password_b64}"}}'
    prof = f'{{"username":"{username}","role":"superadmin"}}'
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<testResults version="1.2">
<httpSample t="90" lt="90" ts="1700000000000" s="true" lb="/admin/login" rc="200" rm="OK">
  <responseHeader class="java.lang.String">HTTP/1.1 200 OK
Content-Type: application/json
</responseHeader>
  <requestHeader class="java.lang.String">Host: api.demo.local
Content-Type: text/plain;charset=UTF-8
</requestHeader>
  <responseData class="java.lang.String">&quot;Auth_token: tok_123456&quot;</responseData>
  <method class="java.lang.String">POST</method>
  <queryString class="java.lang.String"></queryString>
  <java.net.URL>https://api.demo.local/admin/login</java.net.URL>
  <samplerData class="java.lang.String">POST https://api.demo.local/admin/login

POST data:
{body}

[no cookies]
</samplerData>
</httpSample>
<httpSample t="40" lt="40" ts="1700000000500" s="true" lb="/profile" rc="200" rm="OK">
  <responseHeader class="java.lang.String">HTTP/1.1 200 OK
Content-Type: application/json
</responseHeader>
  <requestHeader class="java.lang.String">Host: api.demo.local
Content-Type: application/json
</requestHeader>
  <responseData class="java.lang.String">{{"status":"ok"}}</responseData>
  <method class="java.lang.String">POST</method>
  <queryString class="java.lang.String">{prof}</queryString>
  <java.net.URL>https://api.demo.local/profile</java.net.URL>
</httpSample>
</testResults>
"""


def test_json_base64_credentials_parameterized_without_corrupting_keys_or_paths(
    tmp_path: Path,
) -> None:
    # 1. Identical credentials {"username":"admin","password":"YWRtaW4="} in both runs
    r1 = tmp_path / "same_r1.xml"
    r2 = tmp_path / "same_r2.xml"
    r1.write_text(_wrap_json_login_jtl("admin", "YWRtaW4="), encoding="utf-8")
    r2.write_text(_wrap_json_login_jtl("admin", "YWRtaW4="), encoding="utf-8")

    res_same = run_pipeline(r1, r2, auto_inputs=True)
    assert [p.field for p in res_same.parameters] == ["dp_username", "dp_password"]
    assert res_same.users_csv.strip().splitlines() == [
        "dp_username,dp_password",
        "admin,YWRtaW4=",
        "admin,YWRtaW4=",
    ]
    assert '{"username":"${dp_username}","password":"${dp_password}"}' in res_same.jmx_xml
    # Must NOT corrupt /admin/login path or "role":"superadmin" substring!
    assert "/admin/login" in res_same.jmx_xml
    assert "/${dp_username}/login" not in res_same.jmx_xml
    assert "superadmin" in res_same.jmx_xml
    assert "super${dp_username}" not in res_same.jmx_xml

    # 2. Differing base64 (no '=' padding, 12 chars) + short username via CLI `--auto-inputs`
    r2_diff = tmp_path / "diff_r2.xml"
    r2_diff.write_text(_wrap_json_login_jtl("user2", "dXNlcjEyMzQ1"), encoding="utf-8")
    out_dir = tmp_path / "cli_json_out"
    cli_res = CliRunner().invoke(
        app,
        ["run", "--run1", str(r1), "--run2", str(r2_diff), "--out", str(out_dir)],
    )
    assert cli_res.exit_code == 0
    csv_raw = (out_dir / "enhanced script" / "data" / "users.csv").read_text(encoding="utf-8")
    csv_lines = csv_raw.strip().splitlines()
    assert csv_lines == [
        "dp_username,dp_password",
        "admin,YWRtaW4=",
        "user2,dXNlcjEyMzQ1",
    ]
    jmx_text = (out_dir / "enhanced script" / "final.jmx").read_text(encoding="utf-8")
    assert '{"username":"${dp_username}","password":"${dp_password}"}' in jmx_text
    assert "/admin/login" in jmx_text
    assert "superadmin" in jmx_text


def test_snake_case_variables_and_custom_csv_filename_with_dp_filepath(tmp_path: Path) -> None:
    from correlateiq.extractors import to_snake_var_name
    from correlateiq.parameterize import to_param_var_name
    from correlateiq.pipeline import write_pipeline_outputs

    assert to_snake_var_name("csrf") == "dc_csrf_token"
    assert to_snake_var_name("csrfToken") == "dc_csrf_token"
    assert to_snake_var_name("orderId") == "dc_order_id"
    assert to_snake_var_name("DC_authToken") == "dc_auth_token"
    assert to_param_var_name("username") == "dp_username"
    assert to_param_var_name("DP_firstName") == "dp_first_name"
    assert to_param_var_name("userID") == "dp_user_id"

    paths = generate_standard_fixtures(tmp_path)
    cfg = CorrelateConfig.load(
        overrides={"parameterization": {"csv_filename": "data/user.csv"}}
    )
    result = run_pipeline(
        paths["run1"],
        paths["run2"],
        inputs_path=paths["inputs"],
        config=cfg,
    )
    root = etree.fromstring(result.jmx_xml.encode("utf-8"))
    csv_el = root.find(".//CSVDataSet")
    assert csv_el is not None
    assert csv_el.findtext("stringProp[@name='filename']") == "${dp_filepath}/data/user.csv"

    out_dir = tmp_path / "custom_csv_out"
    written = write_pipeline_outputs(
        result,
        out_dir,
        run1_path=paths["run1"],
        run2_path=paths["run2"],
        param_mode=cfg.parameterization.mode,
        csv_filename=cfg.parameterization.csv_filename,
    )
    assert "enhanced script/data/user.csv" in written
    assert (out_dir / "enhanced script" / "data" / "user.csv").is_file()
