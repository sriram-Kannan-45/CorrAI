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


DP_FILEPATH_EXPR = (
    "${__BeanShell(import org.apache.jmeter.services.FileServer; "
    "FileServer.getFileServer().getBaseDir();)}"
)


def _thread_group_var_prefix(thread_group_name: str) -> str:
    """Derive control-variable prefix preserving ThreadGroup identifier (e.g. SCR01 -> SCR01)."""
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", thread_group_name.strip()).strip("_")
    return cleaned or "SCR01"


def _resolve_default_port(
    default_protocol: str | None,
    default_port: int | None,
) -> str:
    """Return explicit port or standard scheme port (`443` for https, `80` for http)."""
    if default_port is not None:
        return str(default_port)
    proto = (default_protocol or "").strip().lower()
    if proto == "https":
        return "443"
    if proto == "http":
        return "80"
    return ""


def resolve_csv_dataset_filename(csv_filename: str) -> str:
    """Resolve a relative CSV path to `${dp_filepath}/<relative_path>` for JMeter CSVDataSet."""
    raw = csv_filename.strip().replace("\\", "/") or "data/users.csv"
    if raw.startswith("${") or raw.startswith("/") or re.match(r"^[A-Za-z]:/", raw):
        return raw
    if raw.startswith("./"):
        raw = raw[2:]
    raw = raw.lstrip("/") or "data/users.csv"
    return f"${{dp_filepath}}/{raw}"


def build_test_plan(
    name: str = "CorrelateIQ Test Plan",
    udv_parameters: list[Parameter] | None = None,
    *,
    thread_var_name: str = "SCR01_thread",
    loop_var_name: str = "SCR01_iteration",
    default_protocol: str | None = None,
    default_host: str | None = None,
    default_port: int | None = None,
) -> etree._Element:
    """Template: JMeter `<TestPlan>` with default ThreadGroup/Host UDVs and optional params."""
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

    # Default Thread Group, endpoint, and file path vars (thread/ramp/loop used ONLY on ThreadGroup)
    default_vars: list[tuple[str, str]] = [
        (thread_var_name, "1"),
        (loop_var_name, "1"),
        ("dp_rampup", "1"),
    ]
    eff_proto = (default_protocol or ("https" if default_host else "")).strip().lower()
    if eff_proto:
        default_vars.append(("dp_protocol", eff_proto))
    if default_host:
        default_vars.append(("dp_host", default_host))
    eff_port = _resolve_default_port(eff_proto or default_protocol, default_port)
    if eff_port:
        default_vars.append(("dp_port", eff_port))
    default_vars.append(("dp_filepath", DP_FILEPATH_EXPR))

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
    *,
    use_udv_refs: bool = False,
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
    if use_udv_refs:
        eff_proto = (protocol or ("https" if host else "")).strip().lower()
        eff_port = _resolve_default_port(eff_proto or protocol, port)
        _string_prop(cfg, "HTTPSampler.domain", "${dp_host}" if host else "")
        _string_prop(cfg, "HTTPSampler.port", "${dp_port}" if eff_port else "")
        _string_prop(cfg, "HTTPSampler.protocol", "${dp_protocol}" if eff_proto else "")
    else:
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
    _string_prop(csv_el, "filename", resolve_csv_dataset_filename(p_cfg.csv_filename))
    _bool_prop(csv_el, "ignoreFirstLine", True)
    _bool_prop(csv_el, "quotedData", False)
    _bool_prop(csv_el, "recycle", p_cfg.recycle_on_eof)
    _string_prop(csv_el, "shareMode", p_cfg.sharing_mode)
    _bool_prop(csv_el, "stopThread", p_cfg.stop_on_eof)
    _string_prop(csv_el, "variableNames", ",".join(p.field for p in parameters))
    return csv_el


def build_thread_group(
    threads: int | str = "${SCR01_thread}",
    loops: int | str = "${SCR01_iteration}",
    ramp_time: int | str = "${dp_rampup}",
    name: str = "SCR01",
) -> etree._Element:
    """Template: `<ThreadGroup>` with ThreadGroup-only threads, loops, and ramp-up vars."""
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

    use_raw_body = (
        req.body_type in {BodyType.JSON, BodyType.XML, BodyType.RAW, BodyType.MULTIPART}
        and bool(req.body)
    )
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

    same_host = bool(default_host and req.host == default_host)
    same_proto = bool(default_protocol and req.protocol == default_protocol)
    same_port = req.port == default_port
    dom = "" if same_host else req.host
    proto = "" if same_proto else req.protocol
    if same_host and same_proto and same_port:
        prt = ""
    elif req.port is not None:
        prt = str(req.port)
    elif same_proto and default_port is None:
        prt = ""
    else:
        req_p = req.protocol.lower()
        prt = "443" if req_p == "https" else ("80" if req_p == "http" else "")

    _string_prop(sampler, "HTTPSampler.domain", dom)
    _string_prop(sampler, "HTTPSampler.port", prt)
    _string_prop(sampler, "HTTPSampler.protocol", proto)
    _string_prop(sampler, "HTTPSampler.contentEncoding", "UTF-8")
    _string_prop(sampler, "HTTPSampler.path", path_with_query)
    _string_prop(sampler, "HTTPSampler.method", req.method.upper())
    _bool_prop(sampler, "HTTPSampler.follow_redirects", follow_redirects)
    _bool_prop(sampler, "HTTPSampler.auto_redirects", False)
    _bool_prop(sampler, "HTTPSampler.use_keepalive", True)
    _bool_prop(
        sampler,
        "HTTPSampler.DO_MULTIPART_POST",
        req.body_type == BodyType.MULTIPART and not use_raw_body,
    )
    return sampler


def _build_extractor_comment(corr: Correlation, kind_label: str) -> str:
    """Build structured TestPlan.comments text with variable, scope, Match No., and Match Count."""
    parts = [
        f"CorrelateIQ {kind_label}",
        f"Var: ${{{corr.var_name}}}",
        f"Scope: {corr.scope_target or 'body'}",
        f"Match No.: {corr.match_number}",
    ]
    if corr.match_count_run1 is not None and corr.match_count_run2 is not None:
        if corr.match_count_run1 == corr.match_count_run2:
            parts.append(
                f"Match Count: {corr.match_count_run1} "
                f"(Run 1: {corr.match_count_run1}, Run 2: {corr.match_count_run2})"
            )
        else:
            parts.append(
                f"Match Count: Run 1={corr.match_count_run1}, Run 2={corr.match_count_run2}"
            )
    elif corr.match_count_run1 is not None:
        parts.append(f"Match Count: {corr.match_count_run1}")
    if corr.used_in_requests:
        refs = ", ".join(str(i + 1) for i in corr.used_in_requests)
        parts.append(f"Used in req(s): {refs}")
    return " | ".join(parts)


def build_regex_extractor(corr: Correlation, namer: Namer) -> etree._Element:
    """Template: `<RegexExtractor>`."""
    ex = etree.Element(
        "RegexExtractor",
        guiclass="RegexExtractorGui",
        testclass="RegexExtractor",
        testname=namer.name_extractor(corr.var_name),
        enabled="true",
    )
    _string_prop(ex, "TestPlan.comments", _build_extractor_comment(corr, "Regex Extractor"))
    use_headers = "true" if corr.scope_target == "headers" else "false"
    _string_prop(ex, "RegexExtractor.useHeaders", use_headers)
    if corr.scope_all_subsamples:
        _string_prop(ex, "Sample.scope", "all")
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
    _string_prop(ex, "TestPlan.comments", _build_extractor_comment(corr, "JSON Extractor"))
    if corr.scope_all_subsamples:
        _string_prop(ex, "Sample.scope", "all")
    _string_prop(ex, "JSONPostProcessor.referenceNames", corr.var_name)
    _string_prop(ex, "JSONPostProcessor.jsonPathExprs", corr.expression)
    _string_prop(ex, "JSONPostProcessor.match_numbers", str(corr.match_number))
    _string_prop(
        ex,
        "JSONPostProcessor.defaultValues",
        corr.default_value or f"NOT_FOUND_{corr.var_name}",
    )
    return ex


def build_css_extractor(corr: Correlation, namer: Namer) -> etree._Element:
    """Template: `<HtmlExtractor>` (CSS Selector Extractor)."""
    ex = etree.Element(
        "HtmlExtractor",
        guiclass="HtmlExtractorGui",
        testclass="HtmlExtractor",
        testname=namer.name_extractor(corr.var_name),
        enabled="true",
    )
    _string_prop(ex, "TestPlan.comments", _build_extractor_comment(corr, "CSS Selector Extractor"))
    if corr.scope_all_subsamples:
        _string_prop(ex, "Sample.scope", "all")
    _string_prop(ex, "HtmlExtractor.refname", corr.var_name)
    _string_prop(ex, "HtmlExtractor.expr", corr.expression)
    _string_prop(ex, "HtmlExtractor.attribute", corr.css_attribute)
    _string_prop(ex, "HtmlExtractor.match_number", str(corr.match_number))
    _string_prop(ex, "HtmlExtractor.default", corr.default_value or f"NOT_FOUND_{corr.var_name}")
    _bool_prop(ex, "HtmlExtractor.default_empty_value", False)
    _string_prop(ex, "HtmlExtractor.extractor_impl", "JSOUP")
    return ex


def build_boundary_extractor(corr: Correlation, namer: Namer) -> etree._Element:
    """Template: `<BoundaryExtractor>`."""
    ex = etree.Element(
        "BoundaryExtractor",
        guiclass="BoundaryExtractorGui",
        testclass="BoundaryExtractor",
        testname=namer.name_extractor(corr.var_name),
        enabled="true",
    )
    _string_prop(ex, "TestPlan.comments", _build_extractor_comment(corr, "Boundary Extractor"))
    use_headers = "true" if corr.scope_target == "headers" else "false"
    _string_prop(ex, "BoundaryExtractor.useHeaders", use_headers)
    if corr.scope_all_subsamples:
        _string_prop(ex, "Sample.scope", "all")
    _string_prop(ex, "BoundaryExtractor.refname", corr.var_name)
    _string_prop(ex, "BoundaryExtractor.lboundary", corr.left_boundary)
    _string_prop(ex, "BoundaryExtractor.rboundary", corr.right_boundary)
    _string_prop(ex, "BoundaryExtractor.match_number", str(corr.match_number))
    _string_prop(
        ex,
        "BoundaryExtractor.default",
        corr.default_value or f"NOT_FOUND_{corr.var_name}",
    )
    _bool_prop(ex, "BoundaryExtractor.default_empty_value", False)
    return ex


_USERNAME_PARAM_CANDIDATES = (
    "dp_username",
    "dp_user_name",
    "dp_user",
    "dp_login",
    "dp_user_id",
    "dp_userid",
    "dp_email",
)


def _resolve_username_var(parameters: list[Parameter]) -> str | None:
    """Return the JMeter username parameter name (e.g. `dp_username`) if parameterized."""
    fields = [p.field for p in parameters if p.field]
    field_set = set(fields)
    for cand in _USERNAME_PARAM_CANDIDATES:
        if cand in field_set:
            return cand
    for f in fields:
        lower = f.lower()
        if "username" in lower or "user_name" in lower:
            return f
    return None


def build_custom_assertion_message(expected_text: str, username_var: str | None = None) -> str:
    """Format JMeter ResponseAssertion custom failure message."""
    clean = expected_text.strip()
    if len(clean) >= 2 and clean.startswith('"') and clean.endswith('"'):
        clean = clean[1:-1]
    prefix = f'Expected to contain "{clean}"'
    tail = "${__threadGroupName()} || ${__samplerName()} || ${__BeanShell(vars.getIteration();,)}"
    if username_var:
        return f"{prefix} || ${{{username_var}}} || {tail}"
    return f"{prefix} || {tail}"


def build_response_assertion(
    req: Request,
    namer: Namer,
    *,
    username_var: str | None = None,
) -> list[etree._Element]:
    """Template: `<ResponseAssertion>` for safe static body check (no status code assertion)."""
    assertions: list[etree._Element] = []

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
        # Note: Apache JMeter ResponseAssertion uses property name "Asserion.test_strings"
        coll_b = etree.SubElement(ra_body, "collectionProp", name="Asserion.test_strings")
        sp_b = etree.SubElement(coll_b, "stringProp", name="body_token")
        sp_b.text = body_token
        _string_prop(
            ra_body,
            "Assertion.custom_message",
            build_custom_assertion_message(body_token, username_var),
        )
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
    tg_name = cfg.naming.thread_group_name
    tg_prefix = _thread_group_var_prefix(tg_name)
    thread_var = f"{tg_prefix}_thread"
    loop_var = f"{tg_prefix}_iteration"

    test_plan = build_test_plan(
        udv_parameters=parameters if (parameters and use_udv) else None,
        thread_var_name=thread_var,
        loop_var_name=loop_var,
        default_protocol=default_protocol,
        default_host=default_host,
        default_port=default_port,
    )
    plan_tree = _append_with_tree(root_tree, test_plan)

    # Global TestPlan config elements
    if default_host or default_protocol or default_port is not None:
        _append_with_tree(
            plan_tree,
            build_http_request_defaults(
                default_protocol, default_host, default_port, use_udv_refs=True
            ),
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
        threads=f"${{{thread_var}}}",
        loops=f"${{{loop_var}}}",
        ramp_time="${dp_rampup}",
        name=tg_name,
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

    username_var = _resolve_username_var(parameters)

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
                elif corr.extractor_type == ExtractorType.CSS:
                    _append_with_tree(sampler_tree, build_css_extractor(corr, active_namer))
                elif corr.extractor_type == ExtractorType.BOUNDARY:
                    _append_with_tree(sampler_tree, build_boundary_extractor(corr, active_namer))
                elif corr.extractor_type == ExtractorType.REGEX:
                    _append_with_tree(sampler_tree, build_regex_extractor(corr, active_namer))

            # Child 3: Response Assertions
            for ra in build_response_assertion(req, active_namer, username_var=username_var):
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
