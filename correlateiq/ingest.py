"""Streaming JTL XML ingestion and content-based readiness validation."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

from lxml import etree

from correlateiq.model import FileFormat, ReadinessMode, ReadinessReport, Sample

SAMPLE_TAGS = frozenset({"httpSample", "sample"})

JMETER_PROPERTIES_SNIPPET = """\
# Add these lines to JMeter's user.properties (or pass via -J flags) before recording/running:
jmeter.save.saveservice.output_format=xml
jmeter.save.saveservice.response_data=true
jmeter.save.saveservice.samplerData=true
jmeter.save.saveservice.requestHeaders=true
jmeter.save.saveservice.responseHeaders=true
jmeter.save.saveservice.url=true
jmeter.save.saveservice.subresults=true"""

_CSV_EXPECTED_TOKENS = {
    "timestamp",
    "elapsed",
    "label",
    "responsecode",
    "responsemessage",
    "threadname",
    "datatype",
    "success",
    "bytes",
}


def detect_jtl_format(file_path: str | Path) -> FileFormat:
    """Detect whether a JTL file is XML, CSV, or unknown based on content."""
    path = Path(file_path)
    with path.open("rb") as fh:
        head = fh.read(4096)

    text = head.decode("utf-8", errors="replace").lstrip("\ufeff \t\r\n")
    if not text:
        return FileFormat.UNKNOWN

    if text.startswith("<"):
        if "<testResults" in text or text.startswith("<?xml"):
            return FileFormat.XML
        return FileFormat.UNKNOWN

    first_line = text.splitlines()[0].strip()
    if "," in first_line:
        cols = {c.strip().strip('"').lower() for c in first_line.split(",")}
        if len(cols & _CSV_EXPECTED_TOKENS) >= 3 or first_line[0].isdigit():
            return FileFormat.CSV

    return FileFormat.UNKNOWN


def _elem_text(elem: Any, tag: str) -> str:
    """Return text of the first direct child element with `tag`."""
    child = elem.find(tag)
    if child is not None and child.text is not None:
        return str(child.text)
    return ""


def _parse_bool(val: str | None, default: bool = True) -> bool:
    if val is None:
        return default
    return val.strip().lower() == "true"


def _parse_int(val: str | None, default: int = 0) -> int:
    if val is None or not val.strip():
        return default
    try:
        return int(val.strip())
    except ValueError:
        return default


def _element_to_sample(elem: Any, index: int) -> Sample:
    """Convert an lxml sample element (and any nested subresults) into a Sample."""
    subresults: list[Sample] = []
    sub_idx = 0
    for child in elem:
        if child.tag in SAMPLE_TAGS:
            subresults.append(_element_to_sample(child, sub_idx))
            sub_idx += 1

    url_text = _elem_text(elem, "java.net.URL")
    return Sample(
        index=index,
        tag=str(elem.tag),
        ts=_parse_int(elem.get("ts")),
        t=_parse_int(elem.get("t")),
        label=elem.get("lb") or "",
        rc=elem.get("rc") or "",
        rm=elem.get("rm") or "",
        thread_name=elem.get("tn") or "",
        success=_parse_bool(elem.get("s"), default=True),
        bytes_received=_parse_int(elem.get("by")),
        hostname=elem.get("hn") or "",
        url=url_text.strip(),
        method=_elem_text(elem, "method").strip(),
        query_string=_elem_text(elem, "queryString"),
        request_header_raw=_elem_text(elem, "requestHeader"),
        response_header_raw=_elem_text(elem, "responseHeader"),
        response_data=_elem_text(elem, "responseData"),
        cookies=_elem_text(elem, "cookies"),
        sampler_data=_elem_text(elem, "samplerData"),
        subresults=subresults,
    )


def _cleanup_element(elem: Any) -> None:
    """Release memory for an lxml element and its already-processed preceding siblings."""
    parent = elem.getparent()
    elem.clear()
    if parent is not None:
        while elem.getprevious() is not None:
            del parent[0]


def iter_samples(file_path: str | Path) -> Iterator[Sample]:
    """Stream top-level `<httpSample>` / `<sample>` elements using `lxml.etree.iterparse`.

    Nested subresult samples are attached to their parent Sample's `subresults` list
    and are not yielded independently. Elements are cleared immediately after parsing
    so large JTL files do not exhaust memory.
    """
    path = Path(file_path)
    sample_depth = 0
    top_index = 0

    context = etree.iterparse(
        str(path),
        events=("start", "end"),
        recover=False,
        huge_tree=True,
    )

    for event, elem in context:
        tag = elem.tag
        if event == "start":
            if tag in SAMPLE_TAGS:
                sample_depth += 1
        elif event == "end":
            if tag in SAMPLE_TAGS:
                if sample_depth == 1:
                    sample = _element_to_sample(elem, top_index)
                    top_index += 1
                    _cleanup_element(elem)
                    sample_depth -= 1
                    yield sample
                else:
                    sample_depth = max(0, sample_depth - 1)
            elif sample_depth == 0:
                _cleanup_element(elem)


def parse_jtl(file_path: str | Path) -> list[Sample]:
    """Parse all top-level samples from an XML JTL file."""
    return list(iter_samples(file_path))


def check_readiness(file_path: str | Path, max_file_size_mb: int = 500) -> ReadinessReport:
    """Inspect a JTL file by content and determine whether it meets FULL readiness.

    Rejects CSV JTLs, malformed XMLs, empty files, files exceeding `max_file_size_mb`,
    and XML JTLs missing responseData, requestHeader, responseHeader, URL, or sampler data.
    """
    path = Path(file_path)
    if not path.exists() or not path.is_file():
        return ReadinessReport(
            file_path=str(path),
            mode=ReadinessMode.REJECT,
            detected_format=FileFormat.UNKNOWN,
            reasons=[f"File does not exist: {path}"],
            guidance="Provide a valid JMeter XML JTL file.",
            recommended_properties=JMETER_PROPERTIES_SNIPPET,
        )

    file_size = path.stat().st_size
    if file_size == 0:
        return ReadinessReport(
            file_path=str(path),
            mode=ReadinessMode.REJECT,
            detected_format=FileFormat.UNKNOWN,
            file_size_bytes=0,
            reasons=["Uploaded JTL file is empty (0 bytes)."],
            guidance="Record or export a non-empty XML JTL file with full save settings.",
            recommended_properties=JMETER_PROPERTIES_SNIPPET,
        )

    max_bytes = max_file_size_mb * 1024 * 1024
    if file_size > max_bytes:
        return ReadinessReport(
            file_path=str(path),
            mode=ReadinessMode.REJECT,
            detected_format=FileFormat.UNKNOWN,
            file_size_bytes=file_size,
            reasons=[
                f"File size ({file_size} bytes) exceeds limit of {max_file_size_mb} MB."
            ],
            guidance="Trim the recording or raise storage.max_upload_mb in config.",
            recommended_properties=JMETER_PROPERTIES_SNIPPET,
        )

    fmt = detect_jtl_format(path)
    if fmt == FileFormat.CSV:
        return ReadinessReport(
            file_path=str(path),
            mode=ReadinessMode.REJECT,
            detected_format=FileFormat.CSV,
            file_size_bytes=file_size,
            missing_fields=[
                "output_format=xml",
                "responseData",
                "samplerData",
                "requestHeader",
                "responseHeader",
                "java.net.URL",
            ],
            reasons=[
                "CSV JTL detected. CSV JTL files do not store HTTP request/response bodies "
                "or headers, so dynamic correlation is impossible."
            ],
            guidance=(
                "Re-run JMeter with XML output and full save settings enabled so request "
                "bodies, response bodies, headers, and URLs are captured."
            ),
            recommended_properties=JMETER_PROPERTIES_SNIPPET,
        )

    if fmt != FileFormat.XML:
        return ReadinessReport(
            file_path=str(path),
            mode=ReadinessMode.REJECT,
            detected_format=FileFormat.UNKNOWN,
            file_size_bytes=file_size,
            reasons=["Unrecognized file format. Expected a JMeter XML <testResults> JTL file."],
            guidance="Ensure JMeter writes XML JTL output using the properties below.",
            recommended_properties=JMETER_PROPERTIES_SNIPPET,
        )

    sample_count = 0
    subresult_count = 0
    samples_with_response_data = 0
    samples_with_request_headers = 0
    samples_with_response_headers = 0
    has_root_test_results = False
    has_response_data_tag = False
    has_request_header_tag = False
    has_response_header_tag = False
    has_url_tag = False
    has_nonempty_url = False
    has_query_or_sampler_tag = False
    has_method_tag = False
    has_body_on_write_method = False
    saw_write_method = False

    sample_depth = 0
    cur_has_rd = False
    cur_has_rqh = False
    cur_has_rsh = False
    cur_method = ""
    cur_has_body = False

    try:
        context = etree.iterparse(
            str(path),
            events=("start", "end"),
            recover=False,
            huge_tree=True,
        )
        for event, elem in context:
            tag = elem.tag
            if event == "start":
                if tag == "testResults":
                    has_root_test_results = True
                elif tag in SAMPLE_TAGS:
                    sample_depth += 1
                    if sample_depth == 1:
                        cur_has_rd = False
                        cur_has_rqh = False
                        cur_has_rsh = False
                        cur_method = ""
                        cur_has_body = False
                    else:
                        subresult_count += 1
            elif event == "end":
                if sample_depth >= 1 and tag not in SAMPLE_TAGS:
                    text = elem.text or ""
                    if tag == "responseData":
                        has_response_data_tag = True
                        if text.strip():
                            cur_has_rd = True
                    elif tag == "requestHeader":
                        has_request_header_tag = True
                        if text.strip():
                            cur_has_rqh = True
                    elif tag == "responseHeader":
                        has_response_header_tag = True
                        if text.strip():
                            cur_has_rsh = True
                    elif tag == "java.net.URL":
                        has_url_tag = True
                        if text.strip():
                            has_nonempty_url = True
                    elif tag == "method":
                        has_method_tag = True
                        cur_method = text.strip().upper()
                    elif tag in ("queryString", "samplerData"):
                        has_query_or_sampler_tag = True
                        if text.strip():
                            cur_has_body = True
                            if tag == "samplerData":
                                first_tok = text.strip().splitlines()[0].split()
                                if len(first_tok) >= 2 and first_tok[1].startswith(
                                    ("http://", "https://")
                                ):
                                    has_url_tag = True
                                    has_nonempty_url = True
                elif tag in SAMPLE_TAGS:
                    if sample_depth == 1:
                        sample_count += 1
                        if cur_has_rd:
                            samples_with_response_data += 1
                        if cur_has_rqh:
                            samples_with_request_headers += 1
                        if cur_has_rsh:
                            samples_with_response_headers += 1
                        if cur_method in {"POST", "PUT", "PATCH"}:
                            saw_write_method = True
                            if cur_has_body:
                                has_body_on_write_method = True
                        _cleanup_element(elem)
                    sample_depth = max(0, sample_depth - 1)
                elif sample_depth == 0:
                    _cleanup_element(elem)
    except etree.XMLSyntaxError as exc:
        return ReadinessReport(
            file_path=str(path),
            mode=ReadinessMode.REJECT,
            detected_format=FileFormat.XML,
            file_size_bytes=file_size,
            sample_count=sample_count,
            reasons=[f"Invalid XML JTL file: {exc}"],
            guidance="Verify the JTL file was completely flushed and not truncated.",
            recommended_properties=JMETER_PROPERTIES_SNIPPET,
        )

    if not has_root_test_results or sample_count == 0:
        return ReadinessReport(
            file_path=str(path),
            mode=ReadinessMode.REJECT,
            detected_format=FileFormat.XML,
            file_size_bytes=file_size,
            sample_count=sample_count,
            reasons=["XML file contains no <httpSample> or <sample> entries under <testResults>."],
            guidance="Record a business flow in JMeter and export the full XML JTL.",
            recommended_properties=JMETER_PROPERTIES_SNIPPET,
        )

    has_response_data = has_response_data_tag and samples_with_response_data > 0
    has_request_headers = has_request_header_tag and samples_with_request_headers > 0
    has_response_headers = has_response_header_tag and samples_with_response_headers > 0
    has_url = has_url_tag and has_nonempty_url
    has_sampler_data = (
        (has_query_or_sampler_tag and has_method_tag)
        and (not saw_write_method or has_body_on_write_method or has_query_or_sampler_tag)
    )
    if saw_write_method and not has_body_on_write_method and not has_query_or_sampler_tag:
        has_sampler_data = False

    missing: list[str] = []
    if not has_response_data:
        missing.append("responseData")
    if not has_request_headers:
        missing.append("requestHeader")
    if not has_response_headers:
        missing.append("responseHeader")
    if not has_url:
        missing.append("java.net.URL")
    if not has_sampler_data:
        missing.append("samplerData")

    if missing:
        return ReadinessReport(
            file_path=str(path),
            mode=ReadinessMode.REJECT,
            detected_format=FileFormat.XML,
            file_size_bytes=file_size,
            sample_count=sample_count,
            subresult_count=subresult_count,
            samples_with_response_data=samples_with_response_data,
            samples_with_request_headers=samples_with_request_headers,
            samples_with_response_headers=samples_with_response_headers,
            has_response_data=has_response_data,
            has_request_headers=has_request_headers,
            has_response_headers=has_response_headers,
            has_sampler_data=has_sampler_data,
            has_url=has_url,
            has_subresults=subresult_count > 0,
            missing_fields=missing,
            reasons=["JTL XML is missing required capture data: " + ", ".join(missing)],
            guidance=(
                "CorrelateIQ requires full HTTP request/response bodies, headers, and URLs "
                "to detect dynamic values and build extractors. Configure JMeter with all "
                "save properties below and re-record."
            ),
            recommended_properties=JMETER_PROPERTIES_SNIPPET,
        )

    return ReadinessReport(
        file_path=str(path),
        mode=ReadinessMode.FULL,
        detected_format=FileFormat.XML,
        file_size_bytes=file_size,
        sample_count=sample_count,
        subresult_count=subresult_count,
        samples_with_response_data=samples_with_response_data,
        samples_with_request_headers=samples_with_request_headers,
        samples_with_response_headers=samples_with_response_headers,
        has_response_data=True,
        has_request_headers=True,
        has_response_headers=True,
        has_sampler_data=True,
        has_url=True,
        has_subresults=subresult_count > 0,
        missing_fields=[],
        reasons=[],
        guidance="All required fields (bodies, headers, sampler data, URLs) are present.",
        recommended_properties=JMETER_PROPERTIES_SNIPPET,
    )
