"""Parse non-correlated JMeter `.jmx` files to extract Transaction Controllers and HTTP Samplers."""

from __future__ import annotations

import re
from pathlib import Path

from lxml import etree
from pydantic import BaseModel, Field

_SCHEME_HOST_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://([^/]*)(/.*)?$")
_DYNAMIC_SEG_RE = re.compile(
    r"^(?:\d+|[0-9a-fA-F]{8}-[0-9a-fA-F-]{27}|[0-9a-fA-F]{16,}|\$\{[^}]+\})$"
)


class RecordedSampler(BaseModel):
    """HTTP Sampler extracted from a recorded JMeter `.jmx` test plan."""

    index: int
    tx_id: str | None = None
    tx_name: str | None = None
    sampler_name: str = ""
    method: str = "GET"
    host: str = ""
    raw_path: str = "/"
    norm_path: str = "/"
    gen_path: str = "/"
    query_keys: tuple[str, ...] = Field(default_factory=tuple)


def normalize_jmx_path(raw_path: str) -> tuple[str, str, tuple[str, ...]]:
    """Split optional scheme/host and query string from a JMeter `HTTPSampler.path`.

    Returns `(inferred_host, clean_norm_path, sorted_query_keys)`.
    """
    text = (raw_path or "").strip()
    inferred_host = ""
    query_keys: list[str] = []

    if "?" in text:
        path_part, query_part = text.split("?", 1)
        query_part = query_part.split("#", 1)[0]
        for pair in query_part.split("&"):
            key = pair.split("=", 1)[0].strip()
            if key:
                query_keys.append(key)
    else:
        path_part = text.split("#", 1)[0]

    m = _SCHEME_HOST_RE.match(path_part)
    if m:
        inferred_host = m.group(1).split(":", 1)[0].strip().lower()
        path_part = m.group(2) or "/"

    if not path_part:
        path_part = "/"
    elif not path_part.startswith("/"):
        path_part = "/" + path_part

    collapsed = re.sub(r"/{2,}", "/", path_part)
    if len(collapsed) > 1:
        collapsed = collapsed.rstrip("/")
    return inferred_host, collapsed, tuple(sorted(set(query_keys)))


def generalize_url_path(path: str) -> str:
    """Normalize numeric, UUID, long hex, and `${var}` path segments into `{id}`."""
    if not path or path == "/":
        return "/"
    segs = [s for s in path.split("/") if s]
    out: list[str] = []
    for seg in segs:
        if _DYNAMIC_SEG_RE.match(seg) or ("${" in seg and "}" in seg):
            out.append("{id}")
        else:
            out.append(seg)
    return "/" + "/".join(out)


def _prop_text(el: etree._Element, prop_name: str) -> str:
    for tag in ("stringProp", "intProp", "longProp", "boolProp"):
        node = el.find(f"{tag}[@name='{prop_name}']")
        if node is not None and node.text:
            return str(node.text).strip()
    return ""


def _sampler_arg_keys(el: etree._Element) -> list[str]:
    keys: list[str] = []
    for arg in el.findall(
        "elementProp[@name='HTTPsampler.Arguments']/collectionProp[@name='Arguments.arguments']/elementProp"
    ):
        arg_name = _prop_text(arg, "Argument.name")
        if arg_name:
            keys.append(arg_name)
    return keys


def _iter_hashtree_pairs(
    tree_el: etree._Element,
) -> list[tuple[etree._Element, etree._Element | None]]:
    """Pair each test element inside a `<hashTree>` with its adjacent child `<hashTree>`."""
    children = list(tree_el)
    pairs: list[tuple[etree._Element, etree._Element | None]] = []
    i = 0
    while i < len(children):
        elem = children[i]
        if elem.tag == "hashTree":
            i += 1
            continue
        subtree: etree._Element | None = None
        if i + 1 < len(children) and children[i + 1].tag == "hashTree":
            subtree = children[i + 1]
            i += 2
        else:
            i += 1
        pairs.append((elem, subtree))
    return pairs


def parse_recorded_jmx_text(xml_text: str) -> list[RecordedSampler]:
    """Parse JMeter `.jmx` XML text into ordered HTTP samplers with Transaction metadata."""
    parser = etree.XMLParser(resolve_entities=False, recover=False)
    try:
        root = etree.fromstring(xml_text.encode("utf-8"), parser=parser)
    except etree.XMLSyntaxError as exc:
        raise ValueError(f"Invalid XML in recorded JMX: {exc}") from exc

    if root.tag != "jmeterTestPlan":
        raise ValueError("Not a valid JMeter .jmx file: root element must be <jmeterTestPlan>.")

    top_tree = root.find("hashTree")
    if top_tree is None:
        raise ValueError("Invalid JMeter .jmx file: missing top-level <hashTree>.")

    samplers: list[RecordedSampler] = []
    tx_counter = 0

    def _walk(
        tree_el: etree._Element,
        active_tx_id: str | None,
        active_tx_name: str | None,
        inherited_host: str,
    ) -> None:
        nonlocal tx_counter
        pairs = _iter_hashtree_pairs(tree_el)

        # Pick up HTTP Request Defaults scoped to this hashTree level first
        scope_host = inherited_host
        for elem, _ in pairs:
            if elem.get("enabled", "true").lower() == "false":
                continue
            if elem.tag == "ConfigTestElement" and elem.get("guiclass") == "HttpDefaultsGui":
                dom = _prop_text(elem, "HTTPSampler.domain").lower()
                if dom:
                    scope_host = dom

        for elem, subtree in pairs:
            if elem.get("enabled", "true").lower() == "false":
                continue

            if elem.tag == "TransactionController":
                tx_counter += 1
                tx_id = f"jmx_tx_{tx_counter:03d}"
                tx_name = (elem.get("testname") or "").strip() or f"T{tx_counter:02d}_Transaction"
                if subtree is not None:
                    _walk(subtree, tx_id, tx_name, scope_host)
                continue

            if elem.tag == "HTTPSamplerProxy":
                method = (_prop_text(elem, "HTTPSampler.method") or "GET").upper()
                raw_path = _prop_text(elem, "HTTPSampler.path") or "/"
                inferred_host, norm_path, url_q_keys = normalize_jmx_path(raw_path)
                domain = (
                    _prop_text(elem, "HTTPSampler.domain").lower()
                    or inferred_host
                    or scope_host
                )
                arg_keys = _sampler_arg_keys(elem)
                merged_q_keys = tuple(sorted(set(url_q_keys) | set(arg_keys)))
                sampler_name = (elem.get("testname") or "").strip() or f"{method} {norm_path}"

                samplers.append(
                    RecordedSampler(
                        index=len(samplers),
                        tx_id=active_tx_id,
                        tx_name=active_tx_name,
                        sampler_name=sampler_name,
                        method=method,
                        host=domain,
                        raw_path=raw_path,
                        norm_path=norm_path,
                        gen_path=generalize_url_path(norm_path),
                        query_keys=merged_q_keys,
                    )
                )

            if subtree is not None:
                _walk(subtree, active_tx_id, active_tx_name, scope_host)

    _walk(top_tree, None, None, "")
    if not samplers:
        raise ValueError("No enabled HTTP Samplers (<HTTPSamplerProxy>) found in recorded .jmx.")
    return samplers


def parse_recorded_jmx(jmx_path: str | Path) -> list[RecordedSampler]:
    """Read and parse a recorded JMeter `.jmx` file from disk."""
    path = Path(jmx_path)
    text = path.read_text(encoding="utf-8-sig")
    return parse_recorded_jmx_text(text)
