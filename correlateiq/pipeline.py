"""End-to-end deterministic offline pipeline orchestrating Steps 1 through 10."""

from __future__ import annotations

import shutil
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from correlateiq.align import align_runs, normalize_path
from correlateiq.config import CorrelateConfig
from correlateiq.diff import (
    collect_same_value_candidates,
    collect_static_input_candidates,
    diff_aligned_pairs,
    is_likely_user_input_field,
)
from correlateiq.extractors import (
    apply_approved_correlations,
    build_and_validate_correlations,
)
from correlateiq.filters import filter_requests
from correlateiq.grouping import group_transactions, group_transactions_from_jmx
from correlateiq.ingest import check_readiness, parse_jtl
from correlateiq.jmx_reader import parse_recorded_jmx
from correlateiq.jmx_writer import generate_jmx
from correlateiq.model import (
    DiffClassification,
    FilteredRequest,
    PipelineResult,
    ReadinessMode,
    Request,
    UserInputRow,
    ValueLocation,
)
from correlateiq.naming import Namer, RuleBasedNamer
from correlateiq.parameterize import parameterize_requests, parse_inputs_csv
from correlateiq.rebuild import extract_common_defaults, rebuild_requests
from correlateiq.report import generate_report_csv, generate_report_html
from correlateiq.source_finder import find_sources


class PipelineError(RuntimeError):
    """Raised when readiness validation or alignment confidence fails."""


def _apply_restored_and_reindex(
    rebuilt1: list[Request],
    rebuilt2: list[Request],
    kept1_pre: list[Request],
    filtered1: list[FilteredRequest],
    kept2_pre: list[Request],
    filtered2: list[FilteredRequest],
    restored_run1_indices: set[int] | None = None,
) -> tuple[list[Request], list[FilteredRequest], list[Request], list[FilteredRequest]]:
    """Restore selected filtered requests across both runs and sequentially re-index kept lists."""
    if restored_run1_indices:
        kept_orig_indices = {r.index for r in kept1_pre} | restored_run1_indices
        restored_sigs = {
            (r.method.upper(), r.host.lower(), normalize_path(r.path))
            for r in rebuilt1
            if r.index in restored_run1_indices
        }
        kept1_pre = [r for r in rebuilt1 if r.index in kept_orig_indices]
        filtered1 = [f for f in filtered1 if f.request.index not in restored_run1_indices]
        restored_r2_indices = {
            f.request.index
            for f in filtered2
            if (f.request.method.upper(), f.request.host.lower(), normalize_path(f.request.path))
            in restored_sigs
        }
        if restored_r2_indices:
            kept2_orig = {r.index for r in kept2_pre} | restored_r2_indices
            kept2_pre = [r for r in rebuilt2 if r.index in kept2_orig]
            filtered2 = [f for f in filtered2 if f.request.index not in restored_r2_indices]

    def _reindex(items: list[Request]) -> list[Request]:
        out: list[Request] = []
        prev_end: int | None = None
        for idx, req in enumerate(items):
            tt = max(0, req.ts - prev_end) if prev_end is not None else 0
            out.append(req.model_copy(update={"index": idx, "think_time_ms": tt}))
            prev_end = req.ts + req.elapsed_ms
        return out

    return _reindex(kept1_pre), filtered1, _reindex(kept2_pre), filtered2


def inspect_filters_for_runs(
    run1_path: str | Path,
    run2_path: str | Path | None = None,
    *,
    config: CorrelateConfig | None = None,
    restored_run1_indices: set[int] | None = None,
) -> dict[str, Any]:
    """Parse Run 1/2 JTLs, preview filter outcomes per host/request, and check alignment."""
    cfg = config or CorrelateConfig.load()
    effective_run2 = run2_path if run2_path is not None else run1_path
    rebuilt1 = rebuild_requests(parse_jtl(run1_path), run_id=1)
    rebuilt2 = rebuilt1 if run2_path is None else rebuild_requests(parse_jtl(effective_run2), 2)

    kept1_pre, filtered1 = filter_requests(rebuilt1, cfg.filters, recompute_think_times=False)
    kept2_pre, filtered2 = filter_requests(rebuilt2, cfg.filters, recompute_think_times=False)
    kept1, filtered1, kept2, filtered2 = _apply_restored_and_reindex(
        rebuilt1, rebuilt2, kept1_pre, filtered1, kept2_pre, filtered2, restored_run1_indices
    )

    if kept1 and kept2:
        al = align_runs(kept1, kept2, cfg.alignment)
        al_passed = al.passed
        al_conf = round(al.overall_confidence, 4)
        al_msg = al.message
    else:
        al_passed = False
        al_conf = 0.0
        al_msg = "No requests remain after filtering."

    # Build per-host breakdown across Run 1 & Run 2
    host_map: dict[str, dict[str, Any]] = {}

    def _ensure_host(r: Request) -> dict[str, Any]:
        key = (r.host or "(unknown)").lower()
        entry = host_map.get(key)
        if entry is None:
            entry = {
                "host": r.host or "(unknown)",
                "protocol": r.protocol,
                "port": r.port,
                "run1_total": 0,
                "run2_total": 0,
                "kept_count": 0,
                "filtered_count": 0,
                "methods": set(),
                "sample_paths": [],
            }
            host_map[key] = entry
        entry["methods"].add(r.method.upper())
        if len(entry["sample_paths"]) < 4 and r.path not in entry["sample_paths"]:
            entry["sample_paths"].append(r.path)
        return entry

    for r in rebuilt1:
        _ensure_host(r)["run1_total"] += 1
    if run2_path is not None:
        for r in rebuilt2:
            _ensure_host(r)["run2_total"] += 1
    else:
        for r in rebuilt1:
            _ensure_host(r)["run2_total"] += 1

    for r in kept1:
        _ensure_host(r)["kept_count"] += 1
    for f in filtered1:
        _ensure_host(f.request)["filtered_count"] += 1

    hosts_out: list[dict[str, Any]] = []
    for entry in host_map.values():
        kept_c = entry["kept_count"]
        filt_c = entry["filtered_count"]
        status = "excluded" if kept_c == 0 else ("mixed" if filt_c > 0 else "kept")
        hosts_out.append(
            {
                "host": entry["host"],
                "protocol": entry["protocol"],
                "port": entry["port"],
                "run1_total": entry["run1_total"],
                "run2_total": entry["run2_total"],
                "kept_count": kept_c,
                "filtered_count": filt_c,
                "methods": sorted(entry["methods"]),
                "sample_paths": entry["sample_paths"],
                "status": status,
            }
        )
    hosts_out.sort(key=lambda h: (-(h["kept_count"] + h["filtered_count"]), h["host"]))

    return {
        "total_run1": len(rebuilt1),
        "kept_run1": len(kept1),
        "filtered_run1": len(filtered1),
        "total_run2": len(rebuilt2),
        "kept_run2": len(kept2),
        "filtered_run2": len(filtered2),
        "alignment_passed": al_passed,
        "alignment_confidence": al_conf,
        "alignment_message": al_msg,
        "hosts": hosts_out,
        "kept_preview": [
            {
                "index": r.index,
                "method": r.method,
                "host": r.host,
                "port": r.port,
                "protocol": r.protocol,
                "path": r.path,
                "url": r.raw_url or r.path,
                "content_type": r.response_content_type,
                "status_code": r.status_code,
            }
            for r in kept1[:250]
        ],
        "filtered_preview": [
            {
                "index": f.request.index,
                "method": f.request.method,
                "host": f.request.host,
                "path": f.request.path,
                "url": f.request.raw_url or f.request.path,
                "rule": f.rule,
                "reason": f.reason,
                "content_type": f.request.response_content_type,
            }
            for f in filtered1[:250]
        ],
    }


def run_pipeline(
    run1_path: str | Path,
    run2_path: str | Path | None = None,
    *,
    config: CorrelateConfig | None = None,
    inputs_path: str | Path | None = None,
    user_inputs: list[UserInputRow] | None = None,
    recorded_jmx_path: str | Path | None = None,
    namer: Namer | None = None,
    stage_callback: Callable[[str], None] | None = None,
    restored_run1_indices: set[int] | None = None,
    auto_inputs: bool = False,
) -> PipelineResult:
    """Execute the full deterministic CorrelateIQ pipeline on one or two XML JTL runs."""
    cfg = config or CorrelateConfig.load()
    active_namer = namer or RuleBasedNamer(cfg.naming)
    effective_run2 = run2_path if run2_path is not None else run1_path

    def _stage(name: str) -> None:
        if stage_callback is not None:
            stage_callback(name)

    _stage("Parsing")
    r1_readiness = check_readiness(run1_path, max_file_size_mb=cfg.ingestion.max_file_size_mb)
    r2_readiness = (
        r1_readiness
        if run2_path is None
        else check_readiness(effective_run2, max_file_size_mb=cfg.ingestion.max_file_size_mb)
    )

    if r1_readiness.mode == ReadinessMode.REJECT:
        raise PipelineError(
            f"Run 1 JTL rejected: {'; '.join(r1_readiness.reasons)}\n"
            f"{r1_readiness.guidance}\n{r1_readiness.recommended_properties}"
        )
    if r2_readiness.mode == ReadinessMode.REJECT:
        raise PipelineError(
            f"Run 2 JTL rejected: {'; '.join(r2_readiness.reasons)}\n"
            f"{r2_readiness.guidance}\n{r2_readiness.recommended_properties}"
        )

    samples1 = parse_jtl(run1_path)
    samples2 = samples1 if run2_path is None else parse_jtl(effective_run2)
    rebuilt1 = rebuild_requests(samples1, run_id=1)
    rebuilt2 = rebuild_requests(samples2, run_id=2)

    _stage("Filtering")
    kept1_pre, filtered1 = filter_requests(rebuilt1, cfg.filters, recompute_think_times=False)
    kept2_pre, filtered2 = filter_requests(rebuilt2, cfg.filters, recompute_think_times=False)

    kept1_seq, filtered1, kept2_seq, filtered2 = _apply_restored_and_reindex(
        rebuilt1,
        rebuilt2,
        kept1_pre,
        filtered1,
        kept2_pre,
        filtered2,
        restored_run1_indices,
    )

    common_headers, def_proto, def_host, def_port, kept1 = extract_common_defaults(
        kept1_seq, app_host_override=cfg.app_host
    )
    _, _, _, _, kept2 = extract_common_defaults(kept2_seq, app_host_override=cfg.app_host)

    if not kept1 and not kept2:
        if not rebuilt1 and not rebuilt2:
            raise PipelineError(
                f"Parsed {len(samples1)} Run 1 and {len(samples2)} Run 2 XML sample(s), but 0 "
                "contained HTTP/HTTPS URLs (<java.net.URL> or HTTP samplerData). CorrelateIQ "
                "supports both HTTP and HTTPS traffic; verify JMeter saved URLs or unwrap "
                "HTTP samplers."
            )
        top_rules = ", ".join(
            f"{rule} ({cnt})"
            for rule, cnt in Counter(f.rule for f in filtered1).most_common(5)
        )
        seen_hosts = sorted({r.host for r in rebuilt1 if r.host})[:8]
        raise PipelineError(
            "Both runs contain 0 kept requests after filtering "
            f"(Run 1 rebuilt {len(rebuilt1)} HTTP/HTTPS requests, filtered {len(filtered1)}; "
            f"Run 2 rebuilt {len(rebuilt2)}, filtered {len(filtered2)}). "
            f"Top matching filter rules: {top_rules or 'none'}. "
            f"Discovered hosts: {seen_hosts or ['(none)']}. "
            "Check Include Hosts / Exclude Hosts / Exclude Methods or click 'Inspect Filters'."
        )

    _stage("Aligning")
    alignment = align_runs(kept1, kept2, cfg.alignment)
    if not alignment.passed:
        raise PipelineError(alignment.message)

    _stage("Diffing")
    parsed_inputs = list(user_inputs or [])
    if inputs_path is not None:
        parsed_inputs.extend(parse_inputs_csv(inputs_path))

    raw_diffs = diff_aligned_pairs(
        alignment.pairs, cfg.diff, parsed_inputs, apply_short_filter=False
    )
    if cfg.correlation.detect_same_value_tokens:
        raw_diffs.extend(
            collect_same_value_candidates(
                alignment.pairs,
                cfg.diff,
                cfg.correlation,
                parsed_inputs,
                detect_dates=cfg.correlation.detect_same_value_dates,
            )
        )

    _stage("Correlating")
    diffs, sources = find_sources(
        raw_diffs,
        alignment.pairs,
        cfg.diff,
        allowed_encodings=cfg.correlation.check_encodings,
        corr_settings=cfg.correlation,
    )

    if auto_inputs:
        req_by_idx = {r.index: r for r in kept1}
        seen_inputs = {(u.field.strip().lower(), u.run1_value) for u in parsed_inputs}
        updated_diffs_auto = []
        for d in diffs:
            is_input_loc = d.location in {
                ValueLocation.BODY_JSON,
                ValueLocation.BODY_FORM,
                ValueLocation.QUERY,
            }
            if (
                d.classification == DiffClassification.UNKNOWN
                and d.ignore_reason != "Value is in ignore_values list"
                and is_input_loc
                and max(len(d.run1_value), len(d.run2_value)) >= 2
                and (not d.ignored or is_likely_user_input_field(d.field_name))
            ):
                updated_diffs_auto.append(
                    d.model_copy(
                        update={
                            "classification": DiffClassification.USER_INPUT,
                            "ignored": False,
                            "reason": f"Auto-detected user input '{d.field_name}'.",
                        }
                    )
                )
                key = (d.field_name.strip().lower(), d.run1_value)
                if key not in seen_inputs:
                    seen_inputs.add(key)
                    src_req = req_by_idx.get(d.run1_request_index)
                    parsed_inputs.append(
                        UserInputRow(
                            field=d.field_name,
                            run1_value=d.run1_value,
                            run2_value=d.run2_value,
                            where_used=f"{src_req.method} {src_req.path}" if src_req else "",
                        )
                    )
            else:
                updated_diffs_auto.append(d)
        diffs = updated_diffs_auto

        static_inputs = collect_static_input_candidates(
            alignment.pairs, parsed_inputs, ignore_values=cfg.diff.ignore_values
        )
        parsed_inputs.extend(static_inputs)

    correlations, correlated_r1 = build_and_validate_correlations(
        sources, diffs, alignment.pairs, kept1, cfg.diff
    )

    parameters, parameterized_r1, users_csv = parameterize_requests(
        correlated_r1, diffs, parsed_inputs
    )

    recorded_jmx_meta: dict[str, object] = {}
    if recorded_jmx_path is not None:
        recorded_samplers = parse_recorded_jmx(recorded_jmx_path)
        mapped_txs, matched_count = group_transactions_from_jmx(
            parameterized_r1,
            recorded_samplers,
            config=cfg.grouping,
            namer=active_namer,
        )
        recorded_jmx_meta = {
            "recorded_jmx_source": str(recorded_jmx_path),
            "recorded_jmx_matched": matched_count,
            "recorded_jmx_samplers_total": len(recorded_samplers),
        }
        if mapped_txs:
            transactions = mapped_txs
        else:
            recorded_jmx_meta["recorded_jmx_fallback"] = True
            transactions = group_transactions(
                parameterized_r1,
                correlations=correlations,
                config=cfg.grouping,
                namer=active_namer,
                tx_name_overrides=cfg.transaction_names,
            )
    else:
        transactions = group_transactions(
            parameterized_r1,
            correlations=correlations,
            config=cfg.grouping,
            namer=active_namer,
            tx_name_overrides=cfg.transaction_names,
        )

    _stage("Building JMX")
    jmx_xml = generate_jmx(
        requests=parameterized_r1,
        transactions=transactions,
        correlations=correlations,
        parameters=parameters,
        common_headers=common_headers,
        default_protocol=def_proto,
        default_host=def_host,
        default_port=def_port,
        config=cfg,
        namer=active_namer,
    )

    report_csv = generate_report_csv(correlations, parameters, cfg)
    report_html = generate_report_html(
        correlations=correlations,
        parameters=parameters,
        filtered_run1=filtered1,
        alignment=alignment,
        config=cfg,
    )

    return PipelineResult(
        readiness_run1=r1_readiness,
        readiness_run2=r2_readiness,
        run1_requests_total=len(rebuilt1),
        run2_requests_total=len(rebuilt2),
        run1_kept=kept1,
        run2_kept=kept2,
        filtered_run1=filtered1,
        filtered_run2=filtered2,
        common_headers=common_headers,
        default_protocol=def_proto,
        default_host=def_host,
        default_port=def_port,
        alignment=alignment,
        diffs=diffs,
        correlations=correlations,
        parameters=parameters,
        transactions=transactions,
        jmx_xml=jmx_xml,
        users_csv=users_csv,
        report_html=report_html,
        report_csv=report_csv,
        metadata={
            "parameterized_requests": [r.model_dump() for r in parameterized_r1],
            "user_inputs": [u.model_dump() for u in parsed_inputs],
            "run1_source": str(run1_path),
            "run2_source": str(run2_path),
            **recorded_jmx_meta,
        },
    )


def regenerate_artifacts(
    result: PipelineResult,
    config: CorrelateConfig | None = None,
    namer: Namer | None = None,
) -> PipelineResult:
    """Regenerate final.jmx, users.csv, and reports using current approved correlations/transactions."""  # noqa: E501
    cfg = config or CorrelateConfig.load()
    active_namer = namer or RuleBasedNamer(cfg.naming)

    correlated_r1 = apply_approved_correlations(result.correlations, result.run1_kept)
    raw_inputs = [UserInputRow.model_validate(u) for u in result.metadata.get("user_inputs", [])]

    # Sync promoted/removed user_inputs against diffs so deletions revert cleanly
    input_pairs = {(u.run1_value, u.run2_value): u for u in raw_inputs}
    updated_diffs = []
    for d in result.diffs:
        matched_u = input_pairs.get((d.run1_value, d.run2_value))
        if matched_u is not None and d.classification == DiffClassification.UNKNOWN:
            updated_diffs.append(
                d.model_copy(
                    update={
                        "field_name": matched_u.field,
                        "classification": DiffClassification.USER_INPUT,
                        "ignored": False,
                        "reason": f"User input parameter '{matched_u.field}'.",
                    }
                )
            )
        elif matched_u is None and d.classification == DiffClassification.USER_INPUT:
            updated_diffs.append(
                d.model_copy(
                    update={
                        "classification": DiffClassification.UNKNOWN,
                        "reason": "Parameter removed; value differs between runs.",
                    }
                )
            )
        else:
            updated_diffs.append(d)

    filtered_corrs = [
        c
        for c in result.correlations
        if not (
            c.correlation_type == "unknown"
            and (c.sample_run1, c.sample_run2) in input_pairs
        )
    ]

    parameters, final_r1, users_csv = parameterize_requests(
        correlated_r1, updated_diffs, raw_inputs
    )

    transactions = result.transactions
    if not transactions:
        transactions = group_transactions(
            final_r1,
            correlations=filtered_corrs,
            config=cfg.grouping,
            namer=active_namer,
            tx_name_overrides=cfg.transaction_names,
        )

    jmx_xml = generate_jmx(
        requests=final_r1,
        transactions=transactions,
        correlations=filtered_corrs,
        parameters=parameters,
        common_headers=result.common_headers,
        default_protocol=result.default_protocol,
        default_host=result.default_host,
        default_port=result.default_port,
        config=cfg,
        namer=active_namer,
    )
    report_csv = generate_report_csv(filtered_corrs, parameters, cfg)
    report_html = generate_report_html(
        correlations=filtered_corrs,
        parameters=parameters,
        filtered_run1=result.filtered_run1,
        alignment=result.alignment,
        config=cfg,
    )

    return result.model_copy(
        update={
            "diffs": updated_diffs,
            "correlations": filtered_corrs,
            "parameters": parameters,
            "transactions": transactions,
            "jmx_xml": jmx_xml,
            "users_csv": users_csv,
            "report_csv": report_csv,
            "report_html": report_html,
            "metadata": {
                **result.metadata,
                "parameterized_requests": [r.model_dump() for r in final_r1],
            },
        }
    )


def _resolve_enhanced_csv_path(enhanced_dir: Path, csv_filename: str) -> tuple[Path, str]:
    """Resolve `csv_filename` cleanly beneath `enhanced_dir` and return `(abs_path, rel_posix)`."""
    raw = csv_filename.strip().replace("\\", "/") or "data/users.csv"
    for prefix in ("${dp_filepath}/", "${dp_filepath}"):
        if raw.startswith(prefix):
            raw = raw[len(prefix) :]
            break
    if raw.startswith("./"):
        raw = raw[2:]
    raw = raw.lstrip("/") or "data/users.csv"
    base_resolved = enhanced_dir.resolve()
    target = (base_resolved / raw).resolve()
    if target != base_resolved and base_resolved not in target.parents:
        raise ValueError(f"csv_filename escapes enhanced script directory: {csv_filename}")
    rel_posix = target.relative_to(base_resolved).as_posix()
    return target, rel_posix


def write_pipeline_outputs(
    result: PipelineResult,
    out_dir: str | Path,
    *,
    run1_path: str | Path | None = None,
    run2_path: str | Path | None = None,
    recorded_jmx_path: str | Path | None = None,
    param_mode: str = "csv",
    csv_filename: str = "data/users.csv",
) -> dict[str, Path]:
    """Write structured project outputs into `out_dir`:

    - `enhanced script/final.jmx`
    - `enhanced script/<csv_filename>` (default `data/users.csv`, when `param_mode == "csv"`)
    - `log/run1.xml` and `log/run2.xml` (copied input JTL logs)
    - `report.html` and `report.csv`
    """
    target = Path(out_dir)
    enhanced_dir = target / "enhanced script"
    log_dir = target / "log"
    enhanced_dir.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(parents=True, exist_ok=True)

    jmx_path = enhanced_dir / "final.jmx"
    jmx_path.write_text(result.jmx_xml, encoding="utf-8")

    html_path = target / "report.html"
    rep_csv_path = target / "report.csv"
    html_path.write_text(result.report_html, encoding="utf-8")
    rep_csv_path.write_text(result.report_csv, encoding="utf-8")

    outputs: dict[str, Path] = {
        "enhanced script/final.jmx": jmx_path,
        "report.html": html_path,
        "report.csv": rep_csv_path,
    }

    csv_path, rel_csv_posix = _resolve_enhanced_csv_path(enhanced_dir, csv_filename)
    if param_mode != "udv":
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        csv_path.write_text(result.users_csv, encoding="utf-8")
        outputs[f"enhanced script/{rel_csv_posix}"] = csv_path
    elif csv_path.exists():
        csv_path.unlink()

    src1 = Path(run1_path or result.metadata.get("run1_source", ""))
    src2 = Path(run2_path or result.metadata.get("run2_source", ""))
    if src1.is_file():
        dst1 = log_dir / "run1.xml"
        if src1.resolve() != dst1.resolve():
            shutil.copy2(src1, dst1)
        outputs["log/run1.xml"] = dst1
    if src2.is_file():
        dst2 = log_dir / "run2.xml"
        if src2.resolve() != dst2.resolve():
            shutil.copy2(src2, dst2)
        outputs["log/run2.xml"] = dst2

    src_jmx_raw = str(recorded_jmx_path or result.metadata.get("recorded_jmx_source", ""))
    if src_jmx_raw:
        src_jmx = Path(src_jmx_raw)
        if src_jmx.is_file():
            rec_dir = target / "recorded script"
            rec_dir.mkdir(parents=True, exist_ok=True)
            dst_jmx = rec_dir / "recorded.jmx"
            if src_jmx.resolve() != dst_jmx.resolve():
                shutil.copy2(src_jmx, dst_jmx)
            outputs["recorded script/recorded.jmx"] = dst_jmx

    return outputs
