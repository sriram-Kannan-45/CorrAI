"""In-process background worker thread and job queue for CorrelateIQ."""

from __future__ import annotations

import json
import queue
import threading
import zipfile
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from api.db import Artifact, CorrelationRecord, Job, ParameterRecord
from correlateiq.config import CorrelateConfig, load_config
from correlateiq.model import CorrelationStatus, PipelineResult, UserInputRow
from correlateiq.parameterize import parse_inputs_csv
from correlateiq.pipeline import PipelineError, run_pipeline, write_pipeline_outputs


def build_bundle_zip(
    job_dir: Path,
    files: dict[str, Path],
    param_mode: str = "csv",
) -> Path:
    """Package `enhanced script/` and `log/` into `bundle.zip`."""
    out_dir = job_dir / "out"
    zip_path = out_dir / "bundle.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arcname, file_path in files.items():
            if not file_path.exists():
                continue
            if param_mode == "udv" and arcname.startswith("enhanced script/") and arcname.endswith(
                ".csv"
            ):
                continue
            zf.write(file_path, arcname=arcname)
    return zip_path


def _config_from_job_json(raw_json: str, base_yaml: Path | None = None) -> tuple[CorrelateConfig, list[UserInputRow], set[int]]:  # noqa: E501
    data = json.loads(raw_json) if raw_json else {}
    overrides: dict[str, Any] = {}
    filter_ov: dict[str, Any] = {}
    if data.get("include_hosts") is not None:
        filter_ov["include_hosts"] = data["include_hosts"]
    if data.get("exclude_hosts") is not None:
        filter_ov["exclude_hosts"] = data["exclude_hosts"]
    if data.get("exclude_extensions") is not None:
        filter_ov["exclude_extensions"] = data["exclude_extensions"]
    if data.get("exclude_methods") is not None:
        filter_ov["exclude_methods"] = data["exclude_methods"]
    if data.get("exclude_url_regex") is not None:
        filter_ov["exclude_url_regex"] = data["exclude_url_regex"]
    if data.get("exclude_content_types") is not None:
        filter_ov["exclude_content_types"] = data["exclude_content_types"]
    if filter_ov:
        overrides["filters"] = filter_ov

    if data.get("think_time_gap_ms") is not None:
        overrides["grouping"] = {"think_time_gap_ms": int(data["think_time_gap_ms"])}
    if data.get("min_value_length") is not None:
        overrides["diff"] = {"min_value_length": int(data["min_value_length"])}
    if data.get("alignment_min_confidence") is not None:
        overrides["alignment"] = {"min_confidence": float(data["alignment_min_confidence"])}
    corr_ov: dict[str, Any] = {}
    if data.get("mask_sensitive") is not None:
        overrides["reporting"] = {"mask_sensitive": bool(data["mask_sensitive"])}
        corr_ov["mask_sensitive"] = bool(data["mask_sensitive"])
    if data.get("detect_same_value_tokens") is not None:
        corr_ov["detect_same_value_tokens"] = bool(data["detect_same_value_tokens"])
    if data.get("detect_same_value_dates") is not None:
        corr_ov["detect_same_value_dates"] = bool(data["detect_same_value_dates"])
    if corr_ov:
        overrides["correlation"] = corr_ov
    if data.get("app_host") is not None:
        overrides["app_host"] = data["app_host"] or None
    if data.get("transaction_names") is not None:
        overrides["transaction_names"] = data["transaction_names"]
    if data.get("param_mode") in {"csv", "udv"}:
        overrides["parameterization"] = {"mode": data["param_mode"]}

    cfg = load_config(path=base_yaml, overrides=overrides)
    raw_inputs = [UserInputRow.model_validate(r) for r in data.get("user_inputs", [])]
    restored = {int(i) for i in data.get("restored_run1_indices", [])}
    return cfg, raw_inputs, restored


def persist_pipeline_outputs(
    session: Session,
    job: Job,
    job_dir: Path,
    result: PipelineResult,
    *,
    csv_filename: str | None = None,
) -> None:
    """Persist artifacts, correlations, parameters, and summary into SQLite + disk."""
    out_dir = job_dir / "out"
    cfg_dict = json.loads(job.config_json) if job.config_json else {}
    param_mode = str(cfg_dict.get("param_mode") or "csv")
    if param_mode not in {"csv", "udv"}:
        param_mode = "csv"

    resolved_csv = csv_filename
    if not resolved_csv:
        settings_yaml = job_dir.parent.parent / "config.override.yaml"
        cfg_obj, _, _ = _config_from_job_json(
            job.config_json,
            base_yaml=settings_yaml if settings_yaml.exists() else None,
        )
        resolved_csv = cfg_obj.parameterization.csv_filename

    rec_jmx = job_dir / "recorded.jmx"
    written = write_pipeline_outputs(
        result,
        out_dir,
        run1_path=job_dir / "run1.xml",
        run2_path=job_dir / "run2.xml",
        recorded_jmx_path=rec_jmx if rec_jmx.is_file() else None,
        param_mode=param_mode,
        csv_filename=resolved_csv,
    )
    bundle_path = build_bundle_zip(job_dir, written, param_mode=param_mode)

    artifact_map: dict[str, Path] = {
        "final.jmx": written["enhanced script/final.jmx"],
        "report.html": written["report.html"],
        "report.csv": written["report.csv"],
        "bundle.zip": bundle_path,
    }
    for key, path in written.items():
        if key.startswith("enhanced script/") and key.endswith(".csv"):
            artifact_map["users.csv"] = path
            break

    # Save full PipelineResult JSON for regeneration / UI inspection
    (job_dir / "result.json").write_text(result.model_dump_json(), encoding="utf-8")

    # Clear old Artifact / CorrelationRecord / ParameterRecord for idempotency
    for model_cls in (Artifact, CorrelationRecord, ParameterRecord):
        existing = session.exec(select(model_cls).where(model_cls.job_id == job.id)).all()
        for row in existing:
            session.delete(row)
    session.flush()

    for kind, path in artifact_map.items():
        session.add(Artifact(job_id=job.id, kind=kind, path=str(path)))

    for corr in result.correlations:
        src_desc = (
            f"[{corr.source_request_index}] {corr.source_request_label}"
            if corr.source_request_index is not None
            else ""
        )
        session.add(
            CorrelationRecord(
                id=f"{job.id}_{corr.id}",
                job_id=job.id,
                corr_key=corr.id,
                var_name=corr.var_name,
                correlation_type=corr.correlation_type,
                source_request=src_desc,
                source_request_index=corr.source_request_index,
                expression=corr.expression,
                extractor_type=corr.extractor_type.value if corr.extractor_type else "",
                match_number=corr.match_number,
                scope_target=corr.scope_target,
                confidence=corr.confidence,
                validated=corr.validated,
                status=corr.status.value,
                reason=corr.reason,
                sample_run1=corr.sample_run1,
                sample_run2=corr.sample_run2,
                used_in_json=json.dumps(corr.used_in_requests),
                context_snippet=corr.context_snippet,
                suggested_function=corr.suggested_function or "",
            )
        )

    for param in result.parameters:
        session.add(
            ParameterRecord(
                id=f"{job.id}_{param.id}",
                job_id=job.id,
                field=param.field,
                run1_value=param.run1_value,
                run2_value=param.run2_value,
                used_in_json=json.dumps(param.used_in_requests),
                reason=param.reason,
            )
        )

    approved_count = sum(1 for c in result.correlations if c.status == CorrelationStatus.APPROVED)
    needs_review_count = sum(
        1 for c in result.correlations if c.status == CorrelationStatus.NEEDS_REVIEW
    )
    summary = {
        "requests_total": result.run1_requests_total,
        "requests_kept": len(result.run1_kept),
        "requests_filtered": len(result.filtered_run1),
        "correlations_total": len(result.correlations),
        "correlations_approved": approved_count,
        "needs_review_count": needs_review_count,
        "parameters_count": len(result.parameters),
        "transactions_count": len(result.transactions),
        "alignment_confidence": (
            result.alignment.overall_confidence if result.alignment else 0.0
        ),
        "default_protocol": result.default_protocol,
        "default_host": result.default_host,
        "default_port": result.default_port,
    }
    job.summary_json = json.dumps(summary)
    job.status = "review" if needs_review_count > 0 else "done"
    job.stage = "Completed"
    job.error_message = ""
    session.add(job)
    session.commit()


class JobWorker:
    """Single-worker background queue executing pipeline runs asynchronously."""

    def __init__(self, engine: Any, data_dir: Path) -> None:
        self.engine = engine
        self.data_dir = data_dir
        self._queue: queue.Queue[str] = queue.Queue()
        self._stop_event = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="correlateiq-worker")
        self._thread.start()

    def enqueue(self, job_id: str) -> None:
        self._queue.put(job_id)

    def stop(self) -> None:
        self._stop_event.set()
        self._queue.put("")

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                job_id = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if not job_id:
                continue
            try:
                self._process_job(job_id)
            finally:
                self._queue.task_done()

    def _process_job(self, job_id: str) -> None:
        with Session(self.engine) as session:
            job = session.get(Job, job_id)
            if job is None:
                return
            job_dir = self.data_dir / job.project_id / job.id
            run1_path = job_dir / "run1.xml"
            run2_path = job_dir / "run2.xml"
            inputs_path = job_dir / "inputs.csv"

            def _update_stage(stage: str) -> None:
                with Session(self.engine) as st_sess:
                    j = st_sess.get(Job, job_id)
                    if j is not None:
                        j.stage = stage
                        j.status = "running"
                        st_sess.add(j)
                        st_sess.commit()

            try:
                settings_yaml = self.data_dir / "config.override.yaml"
                cfg, ui_inputs, restored = _config_from_job_json(
                    job.config_json,
                    base_yaml=settings_yaml if settings_yaml.exists() else None,
                )
                if not ui_inputs and inputs_path.exists():
                    ui_inputs = parse_inputs_csv(inputs_path)
                recorded_jmx_path = job_dir / "recorded.jmx"

                result = run_pipeline(
                    run1_path,
                    run2_path,
                    config=cfg,
                    user_inputs=ui_inputs,
                    recorded_jmx_path=recorded_jmx_path if recorded_jmx_path.is_file() else None,
                    stage_callback=_update_stage,
                    restored_run1_indices=restored,
                )
                persist_pipeline_outputs(
                    session,
                    job,
                    job_dir,
                    result,
                    csv_filename=cfg.parameterization.csv_filename,
                )
            except PipelineError as exc:
                job.status = "failed"
                job.stage = "Failed"
                job.error_message = str(exc)
                session.add(job)
                session.commit()
            except Exception as exc:  # pragma: no cover - defensive guard
                job.status = "failed"
                job.stage = "Failed"
                job.error_message = f"Unexpected pipeline error: {exc}"
                session.add(job)
                session.commit()
