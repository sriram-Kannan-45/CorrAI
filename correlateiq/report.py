"""Step 10: Generate offline HTML and CSV reports with sensitive-value masking."""

from __future__ import annotations

import csv
import html
import io

from correlateiq.config import CorrelateConfig
from correlateiq.extractors import is_sensitive_field, mask_value
from correlateiq.model import (
    AlignmentResult,
    Correlation,
    CorrelationStatus,
    FilteredRequest,
    Parameter,
)


def _display_sample(
    value: str,
    field_name: str,
    config: CorrelateConfig,
) -> str:
    if not value:
        return ""
    if config.reporting.mask_sensitive and is_sensitive_field(
        field_name, config.diff.sensitive_field_patterns
    ):
        return mask_value(
            value,
            field_name,
            mask_enabled=True,
            prefix_chars=config.reporting.mask_prefix_chars,
        )
    return value


def _build_report_rows(
    correlations: list[Correlation],
    parameters: list[Parameter],
    config: CorrelateConfig,
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for c in correlations:
        ext_desc = (
            f"{c.extractor_type.value}: {c.expression}"
            if c.extractor_type is not None
            else (c.suggested_function or "-")
        )
        rows.append(
            {
                "variable": c.var_name,
                "type": c.correlation_type,
                "source_request": (
                    f"[{c.source_request_index}] {c.source_request_label}"
                    if c.source_request_index is not None
                    else "-"
                ),
                "extractor": ext_desc,
                "sample_run1": _display_sample(c.sample_run1, c.var_name, config),
                "sample_run2": _display_sample(c.sample_run2, c.var_name, config),
                "requests_using": ",".join(str(i) for i in c.used_in_requests) or "-",
                "confidence": f"{c.confidence:.2f}",
                "status": c.status.value,
                "reason": c.reason,
            }
        )

    for p in parameters:
        rows.append(
            {
                "variable": p.field,
                "type": "parameter",
                "source_request": config.parameterization.csv_filename,
                "extractor": f"CSV Data Set (${{{p.field}}})",
                "sample_run1": _display_sample(p.run1_value, p.field, config),
                "sample_run2": _display_sample(p.run2_value, p.field, config),
                "requests_using": ",".join(str(i) for i in p.used_in_requests) or "-",
                "confidence": "1.00",
                "status": CorrelationStatus.APPROVED.value,
                "reason": p.reason,
            }
        )
    return rows


def generate_report_csv(
    correlations: list[Correlation],
    parameters: list[Parameter],
    config: CorrelateConfig | None = None,
) -> str:
    """Render the correlation & parameterization summary as CSV."""
    cfg = config or CorrelateConfig()
    rows = _build_report_rows(correlations, parameters, cfg)
    buf = io.StringIO()
    fieldnames = [
        "variable",
        "type",
        "source_request",
        "extractor",
        "sample_run1",
        "sample_run2",
        "requests_using",
        "confidence",
        "status",
        "reason",
    ]
    writer = csv.DictWriter(buf, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return buf.getvalue()


def generate_report_html(
    *,
    correlations: list[Correlation],
    parameters: list[Parameter],
    filtered_run1: list[FilteredRequest],
    alignment: AlignmentResult | None,
    config: CorrelateConfig | None = None,
) -> str:
    """Render a self-contained offline HTML report covering correlations, filters, and alignment."""
    cfg = config or CorrelateConfig()
    rows = _build_report_rows(correlations, parameters, cfg)
    unresolved = [c for c in correlations if c.status == CorrelationStatus.NEEDS_REVIEW]

    def _td(val: str) -> str:
        return f"<td>{html.escape(val)}</td>"

    corr_rows_html = "\n".join(
        "<tr>"
        + _td(r["variable"])
        + _td(r["type"])
        + _td(r["source_request"])
        + _td(r["extractor"])
        + _td(r["sample_run1"])
        + _td(r["sample_run2"])
        + _td(r["requests_using"])
        + _td(r["confidence"])
        + _td(r["status"])
        + _td(r["reason"])
        + "</tr>"
        for r in rows
    )

    filter_rows_html = "\n".join(
        "<tr>"
        + _td(str(f.request.index))
        + _td(f.request.method)
        + _td(f.request.raw_url or f.request.path)
        + _td(f.rule)
        + _td(f.reason)
        + "</tr>"
        for f in filtered_run1
    )

    align_rows_html = ""
    if alignment is not None:
        align_rows_html = "\n".join(
            "<tr>"
            + _td(str(p.pair_index))
            + _td(
                f"[{p.run1_index}] {p.run1_request.method} {p.run1_request.path}"
                if p.run1_request
                else "-"
            )
            + _td(
                f"[{p.run2_index}] {p.run2_request.method} {p.run2_request.path}"
                if p.run2_request
                else "-"
            )
            + _td(p.match_type)
            + _td(f"{p.confidence:.2f}")
            + "</tr>"
            for p in alignment.pairs
        )

    def _fmt_suggestion(fn: str | None) -> str:
        return f"(suggested: {html.escape(fn)})" if fn else ""

    unresolved_html = "\n".join(
        f"<li><strong>{html.escape(u.var_name)}</strong> ({html.escape(u.correlation_type)}): "
        f"{html.escape(u.reason)} {_fmt_suggestion(u.suggested_function)}</li>"
        for u in unresolved
    ) or "<li>None</li>"

    align_conf = f"{alignment.overall_confidence:.2f}" if alignment else "0.00"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>CorrelateIQ Correlation Report</title>
  <style>
    body {{
      font-family: system-ui, -apple-system, sans-serif;
      margin: 2rem;
      color: #0f172a;
      background: #f8fafc;
    }}
    h1, h2 {{ color: #1e293b; }}
    .cards {{ display: flex; gap: 1rem; flex-wrap: wrap; margin-bottom: 1.5rem; }}
    .card {{
      background: #fff;
      border: 1px solid #e2e8f0;
      border-radius: 8px;
      padding: 1rem 1.25rem;
      min-width: 140px;
    }}
    .card .num {{ font-size: 1.5rem; font-weight: 700; color: #2563eb; }}
    table {{
      width: 100%;
      border-collapse: collapse;
      background: #fff;
      margin-bottom: 2rem;
      font-size: 0.9rem;
    }}
    th, td {{
      border: 1px solid #e2e8f0;
      padding: 0.5rem 0.75rem;
      text-align: left;
      vertical-align: top;
    }}
    th {{ background: #f1f5f9; font-weight: 600; }}
    code {{ background: #f1f5f9; padding: 0.1rem 0.3rem; border-radius: 4px; }}
  </style>
</head>
<body>
  <h1>CorrelateIQ Report</h1>
  <div class="cards">
    <div class="card">
      <div class="num">{len(correlations)}</div>
      <div>Correlations / Review</div>
    </div>
    <div class="card"><div class="num">{len(parameters)}</div><div>Parameters</div></div>
    <div class="card"><div class="num">{len(filtered_run1)}</div><div>Filtered (Run 1)</div></div>
    <div class="card"><div class="num">{align_conf}</div><div>Alignment Confidence</div></div>
  </div>

  <h2>Correlations &amp; Parameters</h2>
  <table>
    <thead>
      <tr>
        <th>Variable</th><th>Type</th><th>Source</th><th>Extractor</th>
        <th>Run 1</th><th>Run 2</th><th>Used In</th>
        <th>Confidence</th><th>Status</th><th>Reason</th>
      </tr>
    </thead>
    <tbody>{corr_rows_html}</tbody>
  </table>

  <h2>Unresolved / Needs Review</h2>
  <ul>{unresolved_html}</ul>

  <h2>Filtered Requests (Run 1)</h2>
  <table>
    <thead><tr><th>Index</th><th>Method</th><th>URL</th><th>Rule</th><th>Reason</th></tr></thead>
    <tbody>{filter_rows_html}</tbody>
  </table>

  <h2>Alignment</h2>
  <table>
    <thead>
      <tr>
        <th>Pair</th><th>Run 1</th><th>Run 2</th><th>Match Type</th><th>Confidence</th>
      </tr>
    </thead>
    <tbody>{align_rows_html}</tbody>
  </table>
</body>
</html>
"""
