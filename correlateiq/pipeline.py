"""End-to-end deterministic offline pipeline orchestrating Steps 1 through 10."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path

from correlateiq.align import align_runs
from correlateiq.config import CorrelateConfig
from correlateiq.diff import diff_aligned_pairs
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
    PipelineResult,
    ReadinessMode,
    Request,
    UserInputRow,
)
from correlateiq.naming import Namer, RuleBasedNamer
from correlateiq.parameterize import parameterize_requests, parse_inputs_csv
from correlateiq.rebuild import extract_common_defaults, rebuild_requests
from correlateiq.report import generate_report_csv, generate_report_html
from correlateiq.source_finder import find_sources


class PipelineError(RuntimeError):
    """Raised when readiness validation or alignment confidence fails."""


def run_pipeline(
    run1_path: str | Path,
    run2_path: str | Path,
    *,
    config: CorrelateConfig | None = None,
    inputs_path: str | Path | None = None,
    user_inputs: list[UserInputRow] | None = None,
    recorded_jmx_path: str | Path | None = None,
    namer: Namer | None = None,
    stage_callback: Callable[[str], None] | None = None,
    restored_run1_indices: set[int] | None = None,
) -> PipelineResult:
    """Execute the full deterministic CorrelateIQ pipeline on two XML JTL runs."""
    cfg = config or CorrelateConfig.load()
    active_namer = namer or RuleBasedNamer(cfg.naming)

    def _stage(name: str) -> None:
        if stage_callback is not None:
            stage_callback(name)

    _stage("Parsing")
    r1_readiness = check_readiness(run1_path, max_file_size_mb=cfg.ingestion.max_file_size_mb)
    r2_readiness = check_readiness(run2_path, max_file_size_mb=cfg.ingestion.max_file_size_mb)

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
    samples2 = parse_jtl(run2_path)
    rebuilt1 = rebuild_requests(samples1, run_id=1)
    rebuilt2 = rebuild_requests(samples2, run_id=2)

    _stage("Filtering")
    kept1_pre, filtered1 = filter_requests(rebuilt1, cfg.filters, recompute_think_times=False)
    kept2_pre, filtered2 = filter_requests(rebuilt2, cfg.filters, recompute_think_times=False)

    # Allow restoring specific filtered requests by original rebuilt index
    if restored_run1_indices:
        kept_orig_indices = {r.index for r in kept1_pre} | restored_run1_indices
        kept1_pre = [r for r in rebuilt1 if r.index in kept_orig_indices]
        filtered1 = [f for f in filtered1 if f.request.index not in restored_run1_indices]

    # Recompute think times and sequential indices across kept requests
    kept1_seq: list[Request] = []
    prev_end: int | None = None
    for idx, req in enumerate(kept1_pre):
        tt = max(0, req.ts - prev_end) if prev_end is not None else 0
        kept1_seq.append(req.model_copy(update={"index": idx, "think_time_ms": tt}))
        prev_end = req.ts + req.elapsed_ms

    kept2_seq: list[Request] = []
    prev_end2: int | None = None
    for idx, req in enumerate(kept2_pre):
        tt2 = max(0, req.ts - prev_end2) if prev_end2 is not None else 0
        kept2_seq.append(req.model_copy(update={"index": idx, "think_time_ms": tt2}))
        prev_end2 = req.ts + req.elapsed_ms

    common_headers, def_proto, def_host, def_port, kept1 = extract_common_defaults(
        kept1_seq, app_host_override=cfg.app_host
    )
    _, _, _, _, kept2 = extract_common_defaults(kept2_seq, app_host_override=cfg.app_host)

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

    _stage("Correlating")
    diffs, sources = find_sources(
        raw_diffs,
        alignment.pairs,
        cfg.diff,
        allowed_encodings=cfg.correlation.check_encodings,
    )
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


def write_pipeline_outputs(
    result: PipelineResult,
    out_dir: str | Path,
    *,
    run1_path: str | Path | None = None,
    run2_path: str | Path | None = None,
    recorded_jmx_path: str | Path | None = None,
    param_mode: str = "csv",
) -> dict[str, Path]:
    """Write structured project outputs into `out_dir`:

    - `enhanced script/final.jmx`
    - `enhanced script/data/users.csv` (when `param_mode == "csv"`)
    - `log/run1.xml` and `log/run2.xml` (copied input JTL logs)
    - `report.html` and `report.csv`
    """
    target = Path(out_dir)
    enhanced_dir = target / "enhanced script"
    data_dir = enhanced_dir / "data"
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

    if param_mode != "udv":
        data_dir.mkdir(parents=True, exist_ok=True)
        csv_path = data_dir / "users.csv"
        csv_path.write_text(result.users_csv, encoding="utf-8")
        outputs["enhanced script/data/users.csv"] = csv_path
    else:
        stale_csv = data_dir / "users.csv"
        if stale_csv.exists():
            stale_csv.unlink()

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
