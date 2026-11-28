"""Step 9: Valid Apache JMeter 5.6.3 JMX XML builder using per-element templates."""

from __future__ import annotations

import json
import re

from lxml import etree

from correlateiq.config import CorrelateConfig
from correlateiq.grouping import action_from_tx_name
from correlateiq.model import (
    BodyType,
    Correlation,
    CorrelationStatus,
    ExtractorType,
    Parameter,
    Request,
    Transaction,
)
from correlateiq.naming import Namer, RuleBasedNamer


def _bool_prop(parent: etree._Element, name: str, value: bool) -> etree._Element:
    el = etree.SubElement(parent, "boolProp", name=name)
    el.text = "true" if value else "false"
    return el


def _string_prop(parent: etree._Element, name: str, value: str | None) -> etree._Element:
    el = etree.SubElement(parent, "stringProp", name=name)
    if value is not None and value != "":
        el.text = value
    return el


def _int_prop(parent: etree._Element, name: str, value: int) -> etree._Element:
    el = etree.SubElement(parent, "intProp", name=name)
    el.text = str(value)
    return el


def _append_with_tree(
    container_tree: etree._Element, element: etree._Element
) -> etree._Element:
    """Append `element` and its paired `<hashTree>` child into `container_tree`."""
    container_tree.append(element)
    child_tree = etree.SubElement(container_tree, "hashTree")
    return child_tree


def build_test_plan(
    name: str = "CorrelateIQ Test Plan",
    udv_parameters: list[Parameter] | None = None,
) -> etree._Element:
    """Template: JMeter `<TestPlan>` with default ThreadGroup UDVs and optional UDV params."""
    tp = etree.Element(
        "TestPlan",
        guiclass="TestPlanGui",
        testclass="TestPlan",
        testname=name,
        enabled="true",
    )
    _string_prop(tp, "TestPlan.comments", "Generated offline by CorrelateIQ")
    _bool_prop(tp, "TestPlan.functional_mode", False)
    _bool_prop(tp, "TestPlan.tearDown_on_shutdown", True)
    _bool_prop(tp, "TestPlan.serialize_threadgroups", False)
    udv = etree.SubElement(
        tp,
        "elementProp",
        name="TestPlan.user_defined_variables",
        elementType="Arguments",
        guiclass="ArgumentsPanel",
        testclass="Arguments",
        testname="User Defined Variables",
        enabled="true",
    )
    coll = etree.SubElement(udv, "collectionProp", name="Arguments.arguments")

    # Default Thread Group control variables
    default_vars: list[tuple[str, str]] = [
        ("str_01_thread", "1"),
        ("str_01_iteration", "1"),
        ("dp_rampup", "1"),
    ]
    seen_names: set[str] = set()
    for vname, vval in default_vars:
        seen_names.add(vname)
        arg = etree.SubElement(coll, "elementProp", name=vname, elementType="Argument")
        _string_prop(arg, "Argument.name", vname)
        _string_prop(arg, "Argument.value", vval)
        _string_prop(arg, "Argument.metadata", "=")

    for param in udv_parameters or []:
        if param.field in seen_names:
            continue
        seen_names.add(param.field)
        arg = etree.SubElement(coll, "elementProp", name=param.field, elementType="Argument")
        _string_prop(arg, "Argument.name", param.field)
        _string_prop(arg, "Argument.value", param.run1_value)
        _string_prop(arg, "Argument.metadata", "=")

    _string_prop(tp, "TestPlan.user_define_classpath", "")
    return tp


def build_http_request_defaults(
    protocol: str | None,
    host: str | None,
    port: int | None,
) -> etree._Element:
    """Template: HTTP Request Defaults (`<ConfigTestElement>`)."""
    cfg = etree.Element(
        "ConfigTestElement",
        guiclass="HttpDefaultsGui",
        testclass="ConfigTestElement",
        testname="HTTP Request Defaults",
        enabled="true",
    )
    args = etree.SubElement(
        cfg,
        "elementProp",
        name="HTTPsampler.Arguments",
        elementType="Arguments",
        guiclass="HTTPArgumentsPanel",
        testclass="Arguments",
        testname="User Defined Variables",
        enabled="true",
    )
    etree.SubElement(args, "collectionProp", name="Arguments.arguments")
    _string_prop(cfg, "HTTPSampler.domain", host or "")
    _string_prop(cfg, "HTTPSampler.port", str(port) if port is not None else "")
    _string_prop(cfg, "HTTPSampler.protocol", protocol or "")
    _string_prop(cfg, "HTTPSampler.contentEncoding", "UTF-8")
    _string_prop(cfg, "HTTPSampler.path", "")
    _string_prop(cfg, "HTTPSampler.concurrentPool", "6")
    return cfg


def build_header_manager(
    headers: dict[str, str], name: str = "HTTP Header Manager"
) -> etree._Element:
    """Template: `<HeaderManager>`."""
    hm = etree.Element(
        "HeaderManager",
        guiclass="HeaderPanel",
        testclass="HeaderManager",
        testname=name,
        enabled="true",
    )
    coll = etree.SubElement(hm, "collectionProp", name="HeaderManager.headers")
    for k, v in headers.items():
        ep = etree.SubElement(coll, "elementProp", name="", elementType="Header")
        _string_prop(ep, "Header.name", k)
        _string_prop(ep, "Header.value", v)
    return hm


def build_cookie_manager(clear_each_iteration: bool = True) -> etree._Element:
    """Template: `<CookieManager>`."""
    cm = etree.Element(
        "CookieManager",
        guiclass="CookiePanel",
        testclass="CookieManager",
        testname="HTTP Cookie Manager",
        enabled="true",
    )
    etree.SubElement(cm, "collectionProp", name="CookieManager.cookies")
    _bool_prop(cm, "CookieManager.clearEachIteration", clear_each_iteration)
    _bool_prop(cm, "CookieManager.controlledByThreadGroup", False)
    return cm


def build_cache_manager(clear_each_iteration: bool = True) -> etree._Element:
    """Template: `<CacheManager>`."""
    cm = etree.Element(
        "CacheManager",
        guiclass="CacheManagerGui",
        testclass="CacheManager",
        testname="HTTP Cache Manager",
        enabled="true",
    )
    _bool_prop(cm, "clearEachIteration", clear_each_iteration)
    _bool_prop(cm, "useExpires", True)
    _bool_prop(cm, "CacheManager.controlledByThreadGroup", False)
    return cm


def build_csv_data_set(
    parameters: list[Parameter],
    config: CorrelateConfig,
    namer: Namer,
) -> etree._Element:
    """Template: `<CSVDataSet>` for parameterized user inputs."""
    p_cfg = config.parameterization
    csv_el = etree.Element(
        "CSVDataSet",
        guiclass="TestBeanGUI",
        testclass="CSVDataSet",
        testname=namer.name_csv(p_cfg.csv_filename),
        enabled="true",
    )
    _string_prop(csv_el, "delimiter", ",")
    _string_prop(csv_el, "fileEncoding", "UTF-8")
    _string_prop(csv_el, "filename", p_cfg.csv_filename)
    _bool_prop(csv_el, "ignoreFirstLine", True)
    _bool_prop(csv_el, "quotedData", False)
    _bool_prop(csv_el, "recycle", p_cfg.recycle_on_eof)
    _string_prop(csv_el, "shareMode", p_cfg.sharing_mode)
    _bool_prop(csv_el, "stopThread", p_cfg.stop_on_eof)
    _string_prop(csv_el, "variableNames", ",".join(p.field for p in parameters))
    return csv_el


def build_thread_group(
    threads: int | str = "${str_01_thread}",
    loops: int | str = "${str_01_iteration}",
    ramp_time: int | str = "${dp_rampup}",
    name: str = "STR01",
) -> etree._Element:
    """Template: `<ThreadGroup>` with parameterized threads, loops, and ramp-up."""
    tg = etree.Element(
        "ThreadGroup",
        guiclass="ThreadGroupGui",
        testclass="ThreadGroup",
        testname=name,
        enabled="true",
    )
    _string_prop(tg, "ThreadGroup.on_sample_error", "continue")
    mc = etree.SubElement(
        tg,
        "elementProp",
        name="ThreadGroup.main_controller",
        elementType="LoopController",
        guiclass="LoopControlPanel",
        testclass="LoopController",
        testname="Loop Controller",
        enabled="true",
    )
    _string_prop(mc, "LoopController.loops", str(loops))
    _bool_prop(mc, "LoopController.continue_forever", False)
    _string_prop(tg, "ThreadGroup.num_threads", str(threads))
    _string_prop(tg, "ThreadGroup.ramp_time", str(ramp_time))
    _bool_prop(tg, "ThreadGroup.same_user_on_next_iteration", True)
    return tg


def build_transaction_controller(name: str, generate_parent_sample: bool = True) -> etree._Element:
    """Template: `<TransactionController>` with Generate parent sample."""
    tc = etree.Element(
        "TransactionController",
        guiclass="TransactionControllerGui",
        testclass="TransactionController",
        testname=name,
        enabled="true",
    )
    _bool_prop(tc, "TransactionController.includeTimers", False)
    _bool_prop(tc, "TransactionController.parent", generate_parent_sample)
    return tc


def build_http_sampler(
    req: Request,
    sampler_name: str,
    *,
    default_protocol: str | None,
    default_host: str | None,
    default_port: int | None,
    follow_redirects: bool = True,
) -> etree._Element:
    """Template: `<HTTPSamplerProxy>` for GET query params, form args, and raw JSON/XML body."""
    sampler = etree.Element(
        "HTTPSamplerProxy",
        guiclass="HttpTestSampleGui",
        testclass="HTTPSamplerProxy",
        testname=sampler_name,
        enabled="true",
    )

    use_raw_body = req.body_type in {BodyType.JSON, BodyType.XML, BodyType.RAW} and bool(req.body)
    path_with_query = req.path
    if (use_raw_body or req.body_type == BodyType.FORM_URLENCODED) and req.query_params:
        qs = "&".join(f"{k}={v}" for k, v in req.query_params)
        path_with_query = f"{req.path}?{qs}"

    args_el = etree.SubElement(
        sampler,
        "elementProp",
        name="HTTPsampler.Arguments",
        elementType="Arguments",
        guiclass="HTTPArgumentsPanel",
        testclass="Arguments",
        testname="User Defined Variables",
        enabled="true",
    )
    coll = etree.SubElement(args_el, "collectionProp", name="Arguments.arguments")

    if use_raw_body:
        _bool_prop(sampler, "HTTPSampler.postBodyRaw", True)
        ep = etree.SubElement(coll, "elementProp", name="", elementType="HTTPArgument")
        _bool_prop(ep, "HTTPArgument.always_encode", False)
        _string_prop(ep, "Argument.value", req.body)
        _string_prop(ep, "Argument.metadata", "=")
    else:
        _bool_prop(sampler, "HTTPSampler.postBodyRaw", False)
        kv_list = req.form_params if req.body_type == BodyType.FORM_URLENCODED else req.query_params
        for k, v in kv_list:
            ep = etree.SubElement(coll, "elementProp", name=k, elementType="HTTPArgument")
            has_var = "${" in v
            _bool_prop(ep, "HTTPArgument.always_encode", not has_var)
            _string_prop(ep, "Argument.value", v)
            _string_prop(ep, "Argument.metadata", "=")
            _bool_prop(ep, "HTTPArgument.use_equals", True)
            _string_prop(ep, "Argument.name", k)

    dom = "" if (default_host and req.host == default_host) else req.host
    prt = "" if (default_port == req.port and default_host == req.host) else (
        str(req.port) if req.port is not None else ""
    )
    proto = "" if (default_protocol and req.protocol == default_protocol) else req.protocol

    _string_prop(sampler, "HTTPSampler.domain", dom)
    _string_prop(sampler, "HTTPSampler.port", prt)
    _string_prop(sampler, "HTTPSampler.protocol", proto)
    _string_prop(sampler, "HTTPSampler.contentEncoding", "UTF-8")
    _string_prop(sampler, "HTTPSampler.path", path_with_query)
    _string_prop(sampler, "HTTPSampler.method", req.method.upper())
    _bool_prop(sampler, "HTTPSampler.follow_redirects", follow_redirects)
    _bool_prop(sampler, "HTTPSampler.auto_redirects", False)
    _bool_prop(sampler, "HTTPSampler.use_keepalive", True)
    _bool_prop(sampler, "HTTPSampler.DO_MULTIPART_POST", req.body_type == BodyType.MULTIPART)
    return sampler


def build_regex_extractor(corr: Correlation, namer: Namer) -> etree._Element:
    """Template: `<RegexExtractor>`."""
    ex = etree.Element(
        "RegexExtractor",
        guiclass="RegexExtractorGui",
        testclass="RegexExtractor",
        testname=namer.name_extractor(corr.var_name),
        enabled="true",
    )
    use_headers = "true" if corr.scope_target == "headers" else "false"
    _string_prop(ex, "RegexExtractor.useHeaders", use_headers)
    _string_prop(ex, "RegexExtractor.refname", corr.var_name)
    _string_prop(ex, "RegexExtractor.regex", corr.expression)
    _string_prop(ex, "RegexExtractor.template", "$1$")
    _string_prop(ex, "RegexExtractor.default", corr.default_value or f"NOT_FOUND_{corr.var_name}")
    _string_prop(ex, "RegexExtractor.match_number", str(corr.match_number))
    return ex


def build_json_extractor(corr: Correlation, namer: Namer) -> etree._Element:
    """Template: `<JSONPostProcessor>`."""
    ex = etree.Element(
        "JSONPostProcessor",
        guiclass="JSONPostProcessorGui",
        testclass="JSONPostProcessor",
        testname=namer.name_extractor(corr.var_name),
        enabled="true",
    )
    _string_prop(ex, "JSONPostProcessor.referenceNames", corr.var_name)
    _string_prop(ex, "JSONPostProcessor.jsonPathExprs", corr.expression)
    _string_prop(ex, "JSONPostProcessor.match_numbers", str(corr.match_number))
    _string_prop(
        ex,
        "JSONPostProcessor.defaultValues",
        corr.default_value or f"NOT_FOUND_{corr.var_name}",
    )
    return ex


def build_response_assertion(
    req: Request, namer: Namer
) -> list[etree._Element]:
    """Template: `<ResponseAssertion>` for status code and safe static body check."""
    assertions: list[etree._Element] = []
    if req.status_code:
        ra = etree.Element(
            "ResponseAssertion",
            guiclass="AssertionGui",
            testclass="ResponseAssertion",
            testname=namer.name_assertion(f"Status_{req.status_code}"),
            enabled="true",
        )
        # Note: Apache JMeter ResponseAssertion uses property name "Asserion.test_strings"
        coll = etree.SubElement(ra, "collectionProp", name="Asserion.test_strings")
        sp = etree.SubElement(coll, "stringProp", name="status")
        sp.text = req.status_code
        _string_prop(ra, "Assertion.custom_message", "")
        _string_prop(ra, "Assertion.test_field", "Assertion.response_code")
        _bool_prop(ra, "Assertion.assume_success", False)
        _int_prop(ra, "Assertion.test_type", 8)  # Equals
        assertions.append(ra)

    # Simple static body check (never assert on dynamic values)
    body_token = _safe_static_body_token(req)
    if body_token:
        ra_body = etree.Element(
            "ResponseAssertion",
            guiclass="AssertionGui",
            testclass="ResponseAssertion",
            testname=namer.name_assertion("BodyContains"),
            enabled="true",
        )
        coll_b = etree.SubElement(ra_body, "collectionProp", name="Asserion.test_strings")
        sp_b = etree.SubElement(coll_b, "stringProp", name="body_token")
        sp_b.text = body_token
        _string_prop(ra_body, "Assertion.custom_message", "")
        _string_prop(ra_body, "Assertion.test_field", "Assertion.response_data")
        _bool_prop(ra_body, "Assertion.assume_success", False)
        _int_prop(ra_body, "Assertion.test_type", 16)  # Substring
        assertions.append(ra_body)

    return assertions


def _safe_static_body_token(req: Request) -> str:
    if not req.response_data:
        return ""
    ct = req.response_content_type.lower()
    if "json" in ct or req.response_data.lstrip().startswith("{"):
        try:
            obj = json.loads(req.response_data)
            if isinstance(obj, dict):
                for k in obj:
                    if isinstance(k, str) and len(k) >= 3:
                        return f'"{k}"'
        except json.JSONDecodeError:
            pass
    if "html" in ct or "<title>" in req.response_data.lower():
        m = re.search(r"<title>([^<]{2,40})</title>", req.response_data, re.IGNORECASE)
        if m:
            return f"<title>{m.group(1)}</title>"
    return ""


def build_constant_timer(delay_ms: int, action: str, namer: Namer) -> etree._Element:
    """Template: `<ConstantTimer>`."""
    ct = etree.Element(
        "ConstantTimer",
        guiclass="ConstantTimerGui",
        testclass="ConstantTimer",
        testname=namer.name_timer(action),
        enabled="true",
    )
    _string_prop(ct, "ConstantTimer.delay", str(delay_ms))
    return ct


def build_summary_report() -> etree._Element:
    """Template: `<ResultCollector>` Summary Report listener."""
    rc = etree.Element(
        "ResultCollector",
        guiclass="SummaryReport",
        testclass="ResultCollector",
        testname="Summary Report",
        enabled="true",
    )
    _bool_prop(rc, "ResultCollector.error_logging", False)
    obj = etree.SubElement(rc, "objProp")
    name_el = etree.SubElement(obj, "name")
    name_el.text = "saveConfig"
    val = etree.SubElement(obj, "value", **{"class": "SampleSaveConfiguration"})
    for tag, flag in (
        ("time", "true"),
        ("latency", "true"),
        ("timestamp", "true"),
        ("success", "true"),
        ("label", "true"),
        ("code", "true"),
        ("message", "true"),
        ("threadName", "true"),
        ("dataType", "true"),
        ("encoding", "false"),
        ("assertions", "true"),
        ("subresults", "true"),
        ("responseData", "false"),
        ("samplerData", "false"),
        ("xml", "false"),
        ("fieldNames", "true"),
        ("responseHeaders", "false"),
        ("requestHeaders", "false"),
        ("responseDataOnError", "false"),
        ("saveAssertionResultsFailureMessage", "true"),
        ("bytes", "true"),
        ("sentBytes", "true"),
        ("url", "true"),
        ("threadCounts", "true"),
        ("idleTime", "true"),
        ("connectTime", "true"),
    ):
        el = etree.SubElement(val, tag)
        el.text = flag
    _string_prop(rc, "filename", "")
    return rc


def _round_think_time(think_ms: int, min_ms: int, round_step: int) -> int:
    if think_ms <= min_ms or think_ms <= 0:
        return 0
    if round_step <= 1:
        return think_ms
    rounded = int(round(think_ms / round_step) * round_step)
    return max(min_ms, rounded)


def generate_jmx(
    *,
    requests: list[Request],
    transactions: list[Transaction],
    correlations: list[Correlation],
    parameters: list[Parameter],
    common_headers: dict[str, str],
    default_protocol: str | None,
    default_host: str | None,
    default_port: int | None,
    config: CorrelateConfig | None = None,
    namer: Namer | None = None,
) -> str:
    """Assemble a complete, valid Apache JMeter JMX XML document."""
    cfg = config or CorrelateConfig()
    active_namer = namer or RuleBasedNamer(cfg.naming)

    root = etree.Element(
        "jmeterTestPlan",
        version="1.2",
        properties="5.0",
        jmeter=cfg.jmx.jmeter_version,
    )
    root_tree = etree.SubElement(root, "hashTree")

    param_mode = cfg.parameterization.mode.lower()
    use_udv = param_mode == "udv"
    use_csv = not use_udv

    test_plan = build_test_plan(udv_parameters=parameters if (parameters and use_udv) else None)
    plan_tree = _append_with_tree(root_tree, test_plan)

    # Global TestPlan config elements
    if default_host or default_protocol or default_port is not None:
        _append_with_tree(
            plan_tree, build_http_request_defaults(default_protocol, default_host, default_port)
        )
    if common_headers:
        _append_with_tree(plan_tree, build_header_manager(common_headers))
    _append_with_tree(
        plan_tree,
        build_cookie_manager(clear_each_iteration=cfg.jmx.clear_cookies_each_iteration),
    )
    _append_with_tree(
        plan_tree,
        build_cache_manager(clear_each_iteration=cfg.jmx.clear_cache_each_iteration),
    )
    if parameters and use_csv:
        _append_with_tree(plan_tree, build_csv_data_set(parameters, cfg, active_namer))

    tg = build_thread_group(
        threads="${str_01_thread}",
        loops="${str_01_iteration}",
        ramp_time="${dp_rampup}",
        name=cfg.naming.thread_group_name,
    )
    tg_tree = _append_with_tree(plan_tree, tg)

    req_by_index = {r.index: r for r in requests}
    approved_corrs = [
        c
        for c in correlations
        if c.status == CorrelationStatus.APPROVED and c.source_request_index is not None
    ]
    corrs_by_source: dict[int, list[Correlation]] = {}
    for c in approved_corrs:
        assert c.source_request_index is not None
        corrs_by_source.setdefault(c.source_request_index, []).append(c)

    for tx in transactions:
        tc_el = build_transaction_controller(tx.name, generate_parent_sample=True)
        tc_tree = _append_with_tree(tg_tree, tc_el)
        for req_idx in tx.request_indices:
            req = req_by_index.get(req_idx)
            if req is None:
                continue
            sampler_name = tx.sampler_names.get(req_idx, f"{req.method} {req.path}")
            sampler_el = build_http_sampler(
                req,
                sampler_name,
                default_protocol=default_protocol,
                default_host=default_host,
                default_port=default_port,
                follow_redirects=cfg.jmx.follow_redirects,
            )
            sampler_tree = _append_with_tree(tc_tree, sampler_el)

            # Child 1: Per-request Header Manager (if unique headers exist)
            if req.request_headers:
                _append_with_tree(
                    sampler_tree,
                    build_header_manager(req.request_headers, name="Request Headers"),
                )

            # Child 2: Approved Extractors sourced from this request
            for corr in corrs_by_source.get(req.index, []):
                if corr.extractor_type == ExtractorType.JSON:
                    _append_with_tree(sampler_tree, build_json_extractor(corr, active_namer))
                elif corr.extractor_type == ExtractorType.REGEX:
                    _append_with_tree(sampler_tree, build_regex_extractor(corr, active_namer))

            # Child 3: Response Assertions
            for ra in build_response_assertion(req, active_namer):
                _append_with_tree(sampler_tree, ra)

            # Child 4: Constant Timer (if think time above threshold)
            delay = _round_think_time(
                req.think_time_ms, cfg.jmx.min_think_time_ms, cfg.jmx.round_think_time_ms
            )
            if delay > 0:
                action = action_from_tx_name(tx.name, req.path)
                _append_with_tree(sampler_tree, build_constant_timer(delay, action, active_namer))

    # Summary Report listener only
    _append_with_tree(tg_tree, build_summary_report())

    xml_bytes = etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)
    return str(xml_bytes.decode("utf-8"))
