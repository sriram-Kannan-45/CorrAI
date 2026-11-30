"""FastAPI application for CorrelateIQ."""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any
from uuid import uuid4

import yaml
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session, col, select

from api.db import (
    Artifact,
    CorrelationRecord,
    Job,
    ParameterRecord,
    Project,
    create_db_engine,
    get_data_dir,
    init_db,
)
from api.schemas import (
    CorrelationCreate,
    CorrelationOut,
    CorrelationPatch,
    DefaultSettingsPayload,
    FilteredItemOut,
    FilterPreviewPayload,
    FilterPreviewResponse,
    JobConfigPayload,
    JobListItem,
    JobResponse,
    JobSummary,
    ParameterOut,
    ParametersUpdatePayload,
    ProjectCreate,
    ProjectResponse,
    ProjectUpdate,
    RestoreFilteredRequest,
    TransactionCreate,
    TransactionMoveRequest,
    TransactionRenameRequest,
)
from api.worker import JobWorker, _config_from_job_json, persist_pipeline_outputs
from correlateiq.align import align_runs
from correlateiq.config import CorrelateConfig, load_config
from correlateiq.diff import collect_static_input_candidates, diff_aligned_pairs
from correlateiq.extractors import (
    count_extractor_matches,
    is_sensitive_field,
    mask_value,
    to_snake_var_name,
    validate_correlation_edit,
)
from correlateiq.filters import filter_requests
from correlateiq.grouping import validate_transaction_move
from correlateiq.ingest import check_readiness, parse_jtl
from correlateiq.jmx_reader import parse_recorded_jmx
from correlateiq.model import (
    Correlation,
    CorrelationStatus,
    DiffClassification,
    ExtractorType,
    PipelineResult,
    ReadinessMode,
    ReadinessReport,
    Transaction,
    UserInputRow,
    ValueLocation,
)
from correlateiq.parameterize import parse_inputs_csv_text, to_param_var_name
from correlateiq.pipeline import (
    _apply_restored_and_reindex,
    inspect_filters_for_runs,
    regenerate_artifacts,
)
from correlateiq.rebuild import rebuild_requests
from correlateiq.source_finder import find_sources


def _get_effective_config(data_dir: Path) -> CorrelateConfig:
    override_yaml = data_dir / "config.override.yaml"
    return load_config(override_yaml if override_yaml.exists() else None)


def _load_job_config(
    job: Job, data_dir: Path
) -> tuple[CorrelateConfig, list[UserInputRow], set[int]]:
    override_yaml = data_dir / "config.override.yaml"
    return _config_from_job_json(
        job.config_json,
        base_yaml=override_yaml if override_yaml.exists() else None,
    )


def _save_upload_limited(upload: UploadFile, dest: Path, max_mb: int) -> int:
    max_bytes = max_mb * 1024 * 1024
    total = 0
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("wb") as out_fh:
        while True:
            chunk = upload.file.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                out_fh.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(
                    status_code=413,
                    detail=f"File '{upload.filename}' exceeds {max_mb} MB upload limit.",
                )
            out_fh.write(chunk)
    return total


def _mask_display(val: str, field: str, cfg: CorrelateConfig) -> tuple[str, bool]:
    sens = is_sensitive_field(field, cfg.diff.sensitive_field_patterns)
    if sens and cfg.reporting.mask_sensitive and val:
        return (
            mask_value(val, field, mask_enabled=True, prefix_chars=cfg.reporting.mask_prefix_chars),
            True,
        )
    return val, sens


def _mask_snippet(
    snippet: str,
    val1: str,
    val2: str,
    field: str,
    cfg: CorrelateConfig,
) -> str:
    if not snippet or not cfg.reporting.mask_sensitive:
        return snippet
    if not is_sensitive_field(field, cfg.diff.sensitive_field_patterns):
        return snippet
    out = snippet
    for v in (val1, val2):
        if v and v in out:
            masked = mask_value(
                v, field, mask_enabled=True, prefix_chars=cfg.reporting.mask_prefix_chars
            )
            out = out.replace(v, masked)
    return out


def _load_result_json(job_dir: Path) -> PipelineResult | None:
    res_path = job_dir / "result.json"
    if not res_path.exists():
        return None
    return PipelineResult.model_validate_json(res_path.read_text(encoding="utf-8"))


def create_app(data_dir: Path | None = None) -> FastAPI:
    """Create and configure the CorrelateIQ FastAPI application."""
    root_dir = data_dir or get_data_dir()
    engine = create_db_engine(root_dir)
    init_db(engine)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        application.state.worker = JobWorker(engine, root_dir)
        try:
            yield
        finally:
            application.state.worker.stop()

    app = FastAPI(
        title="CorrelateIQ API",
        version="0.1.0",
        description="Offline JMeter JTL correlation, parameterization, and JMX generation API.",
        lifespan=lifespan,
    )
    app.state.engine = engine
    app.state.data_dir = root_dir

    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/api/projects", response_model=ProjectResponse, status_code=201)
    def create_project(payload: ProjectCreate) -> ProjectResponse:
        clean_name = payload.name.strip()
        if not clean_name:
            raise HTTPException(status_code=422, detail="Project name cannot be empty.")
        with Session(engine) as session:
            proj = Project(name=clean_name)
            session.add(proj)
            session.commit()
            session.refresh(proj)
            return ProjectResponse(
                id=proj.id, name=proj.name, created_at=proj.created_at, job_count=0
            )

    @app.patch("/api/projects/{project_id}", response_model=ProjectResponse)
    def update_project(project_id: str, payload: ProjectUpdate) -> ProjectResponse:
        clean_name = payload.name.strip()
        if not clean_name:
            raise HTTPException(status_code=422, detail="Project name cannot be empty.")
        with Session(engine) as session:
            proj = session.get(Project, project_id)
            if proj is None:
                raise HTTPException(status_code=404, detail="Project not found.")
            proj.name = clean_name
            session.add(proj)
            session.commit()
            session.refresh(proj)
            job_count = len(session.exec(select(Job).where(Job.project_id == project_id)).all())
            return ProjectResponse(
                id=proj.id,
                name=proj.name,
                created_at=proj.created_at,
                job_count=job_count,
            )

    @app.delete("/api/projects/{project_id}", status_code=204)
    def delete_project(project_id: str) -> PlainTextResponse:
        with Session(engine) as session:
            proj = session.get(Project, project_id)
            if proj is None:
                raise HTTPException(status_code=404, detail="Project not found.")
            jobs = session.exec(select(Job).where(Job.project_id == project_id)).all()
            for job in jobs:
                for model_cls in (Artifact, CorrelationRecord, ParameterRecord):
                    for row in session.exec(
                        select(model_cls).where(model_cls.job_id == job.id)
                    ).all():
                        session.delete(row)
                session.delete(job)
            session.delete(proj)
            session.commit()
            shutil.rmtree(root_dir / project_id, ignore_errors=True)
        return PlainTextResponse("", status_code=204)

    @app.get("/api/projects", response_model=list[ProjectResponse])
    def list_projects() -> list[ProjectResponse]:
        with Session(engine) as session:
            projects = session.exec(select(Project).order_by(col(Project.created_at).desc())).all()
            jobs = session.exec(select(Job)).all()
            counts: dict[str, int] = {}
            for j in jobs:
                counts[j.project_id] = counts.get(j.project_id, 0) + 1
            return [
                ProjectResponse(
                    id=p.id,
                    name=p.name,
                    created_at=p.created_at,
                    job_count=counts.get(p.id, 0),
                )
                for p in projects
            ]

    @app.get("/api/jobs", response_model=list[JobListItem])
    def list_jobs(project_id: str | None = None) -> list[JobListItem]:
        with Session(engine) as session:
            stmt = select(Job).order_by(col(Job.created_at).desc())
            if project_id:
                stmt = stmt.where(Job.project_id == project_id)
            jobs = session.exec(stmt).all()
            proj_map = {p.id: p.name for p in session.exec(select(Project)).all()}
            out: list[JobListItem] = []
            for j in jobs:
                summary = (
                    JobSummary.model_validate_json(j.summary_json)
                    if j.summary_json and j.summary_json != "{}"
                    else None
                )
                out.append(
                    JobListItem(
                        id=j.id,
                        project_id=j.project_id,
                        project_name=proj_map.get(j.project_id, ""),
                        status=j.status,
                        stage=j.stage,
                        mode=j.mode,
                        created_at=j.created_at,
                        summary=summary,
                    )
                )
            return out

    @app.post("/api/projects/{project_id}/jobs", response_model=JobResponse, status_code=201)
    def create_job(
        project_id: str,
        run1: Annotated[UploadFile, File(...)],
        run2: Annotated[UploadFile | None, File()] = None,
        inputs: Annotated[UploadFile | None, File()] = None,
        recorded_jmx: Annotated[UploadFile | None, File()] = None,
    ) -> JobResponse:
        with Session(engine) as session:
            proj = session.get(Project, project_id)
            if proj is None:
                raise HTTPException(status_code=404, detail="Project not found.")

            cfg = _get_effective_config(root_dir)
            job = Job(project_id=project_id, status="uploaded", stage="Uploaded")
            job_dir = root_dir / project_id / job.id
            run1_dest = job_dir / "run1.xml"
            run2_dest = job_dir / "run2.xml"
            _save_upload_limited(run1, run1_dest, cfg.storage.max_upload_mb)
            single_run = run2 is None or not run2.filename
            if single_run:
                shutil.copy2(run1_dest, run2_dest)
            else:
                assert run2 is not None
                _save_upload_limited(run2, run2_dest, cfg.storage.max_upload_mb)

            user_inputs_list: list[dict[str, str]] = []
            if inputs is not None and inputs.filename:
                inputs_dest = job_dir / "inputs.csv"
                _save_upload_limited(inputs, inputs_dest, 10)
                parsed_rows = parse_inputs_csv_text(inputs_dest.read_text(encoding="utf-8-sig"))
                user_inputs_list = [r.model_dump() for r in parsed_rows]

            has_recorded_jmx = False
            if recorded_jmx is not None and recorded_jmx.filename:
                jmx_dest = job_dir / "recorded.jmx"
                _save_upload_limited(recorded_jmx, jmx_dest, cfg.storage.max_upload_mb)
                try:
                    parse_recorded_jmx(jmx_dest)
                except ValueError as exc:
                    shutil.rmtree(job_dir, ignore_errors=True)
                    raise HTTPException(
                        status_code=422, detail=f"Invalid recorded JMX: {exc}"
                    ) from exc
                has_recorded_jmx = True

            r1_rep = check_readiness(run1_dest, max_file_size_mb=cfg.storage.max_upload_mb)
            r2_rep = check_readiness(run2_dest, max_file_size_mb=cfg.storage.max_upload_mb)
            both_full = (
                r1_rep.mode == ReadinessMode.FULL and r2_rep.mode == ReadinessMode.FULL
            )

            job.mode = ReadinessMode.FULL.value if both_full else ReadinessMode.REJECT.value
            job.status = "validated" if both_full else "failed"
            job.stage = "Validated" if both_full else "Readiness Rejected"
            if not both_full:
                errs = []
                if r1_rep.mode == ReadinessMode.REJECT:
                    errs.append("Run 1: " + "; ".join(r1_rep.reasons))
                if r2_rep.mode == ReadinessMode.REJECT:
                    errs.append("Run 2: " + "; ".join(r2_rep.reasons))
                job.error_message = " | ".join(errs)

            job.readiness_run1_json = r1_rep.model_dump_json()
            job.readiness_run2_json = r2_rep.model_dump_json()
            job.config_json = json.dumps(
                {"user_inputs": user_inputs_list, "has_recorded_jmx": has_recorded_jmx}
            )
            session.add(job)
            session.commit()
            session.refresh(job)
            return _build_job_response(session, job, root_dir)

    @app.get("/api/jobs/{job_id}", response_model=JobResponse)
    def get_job(job_id: str) -> JobResponse:
        with Session(engine) as session:
            job = session.get(Job, job_id)
            if job is None:
                raise HTTPException(status_code=404, detail="Job not found.")
            return _build_job_response(session, job, root_dir)

    @app.post("/api/jobs/{job_id}/config", response_model=JobResponse)
    def save_job_config(job_id: str, payload: JobConfigPayload) -> JobResponse:
        with Session(engine) as session:
            job = session.get(Job, job_id)
            if job is None:
                raise HTTPException(status_code=404, detail="Job not found.")
            existing = json.loads(job.config_json) if job.config_json else {}
            merged = {**existing, **payload.model_dump(exclude_unset=True, exclude_none=True)}
            if merged.get("param_mode") not in {None, "csv", "udv"}:
                merged["param_mode"] = "csv"
            job.config_json = json.dumps(merged)
            if job.mode == ReadinessMode.FULL.value and job.status in {"uploaded", "validated"}:
                job.status = "configured"
            session.add(job)
            session.commit()
            session.refresh(job)
            return _build_job_response(session, job, root_dir)

    def _to_correlation_out(
        rec: CorrelationRecord,
        cfg: CorrelateConfig,
        match_counts: dict[str, tuple[int | None, int | None]],
    ) -> CorrelationOut:
        s1, is_sens = _mask_display(rec.sample_run1, rec.var_name, cfg)
        s2, _ = _mask_display(rec.sample_run2, rec.var_name, cfg)
        snip = _mask_snippet(
            rec.context_snippet, rec.sample_run1, rec.sample_run2, rec.var_name, cfg
        )
        mc1, mc2 = match_counts.get(rec.corr_key, (None, None))
        return CorrelationOut(
            id=rec.id,
            corr_key=rec.corr_key,
            var_name=rec.var_name,
            correlation_type=rec.correlation_type,
            source_request=rec.source_request,
            source_request_index=rec.source_request_index,
            expression=rec.expression,
            extractor_type=rec.extractor_type,
            match_number=rec.match_number,
            match_count_run1=mc1,
            match_count_run2=mc2,
            scope_target=rec.scope_target,
            confidence=rec.confidence,
            validated=rec.validated,
            status=rec.status,
            reason=rec.reason,
            sample_run1=s1,
            sample_run2=s2,
            used_in_requests=json.loads(rec.used_in_json),
            context_snippet=snip,
            suggested_function=rec.suggested_function,
            is_sensitive=is_sens,
        )

    def _match_counts_for_job(job_dir: Path) -> dict[str, tuple[int | None, int | None]]:
        res = _load_result_json(job_dir)
        if res is None:
            return {}
        return {
            c.id: (c.match_count_run1, c.match_count_run2)
            for c in res.correlations
        }

    @app.post("/api/jobs/{job_id}/filters/preview", response_model=FilterPreviewResponse)
    def preview_job_filters(
        job_id: str, payload: FilterPreviewPayload
    ) -> FilterPreviewResponse:
        with Session(engine) as session:
            job = session.get(Job, job_id)
            if job is None:
                raise HTTPException(status_code=404, detail="Job not found.")
            if job.mode != ReadinessMode.FULL.value:
                raise HTTPException(
                    status_code=400,
                    detail="Cannot preview filters: JTL readiness check did not pass FULL mode.",
                )
            job_dir = root_dir / job.project_id / job.id
            existing = json.loads(job.config_json) if job.config_json else {}
            merged = {**existing, **payload.model_dump(exclude_unset=True, exclude_none=True)}
            settings_yaml = root_dir / "config.override.yaml"
            cfg, _, restored = _config_from_job_json(
                json.dumps(merged),
                base_yaml=settings_yaml if settings_yaml.exists() else None,
            )
            r2_path = job_dir / "run2.xml"
            preview = inspect_filters_for_runs(
                job_dir / "run1.xml",
                r2_path if r2_path.exists() else None,
                config=cfg,
                restored_run1_indices=restored or None,
            )
            return FilterPreviewResponse(**preview)

    @app.post("/api/jobs/{job_id}/run", response_model=JobResponse)
    def run_job(job_id: str) -> JobResponse:
        with Session(engine) as session:
            job = session.get(Job, job_id)
            if job is None:
                raise HTTPException(status_code=404, detail="Job not found.")
            if job.mode != ReadinessMode.FULL.value:
                raise HTTPException(
                    status_code=400,
                    detail="Cannot run pipeline: JTL readiness check did not pass FULL mode.",
                )
            job.status = "running"
            job.stage = "Queued"
            job.error_message = ""
            session.add(job)
            session.commit()
            session.refresh(job)
            app.state.worker.enqueue(job_id)
            return _build_job_response(session, job, root_dir)

    @app.get("/api/jobs/{job_id}/correlations", response_model=list[CorrelationOut])
    def list_correlations(job_id: str) -> list[CorrelationOut]:
        with Session(engine) as session:
            job = session.get(Job, job_id)
            if job is None:
                raise HTTPException(status_code=404, detail="Job not found.")
            cfg, _, _ = _load_job_config(job, root_dir)
            match_counts = _match_counts_for_job(root_dir / job.project_id / job.id)
            rows = session.exec(
                select(CorrelationRecord).where(CorrelationRecord.job_id == job_id)
            ).all()
            return [_to_correlation_out(r, cfg, match_counts) for r in rows]

    @app.patch("/api/jobs/{job_id}/correlations/{cid}", response_model=CorrelationOut)
    def patch_correlation(
        job_id: str, cid: str, payload: CorrelationPatch
    ) -> CorrelationOut:
        with Session(engine) as session:
            job = session.get(Job, job_id)
            if job is None:
                raise HTTPException(status_code=404, detail="Job not found.")
            rec = session.get(CorrelationRecord, cid)
            if rec is None or rec.job_id != job_id:
                raise HTTPException(status_code=404, detail="Correlation not found.")

            job_dir = root_dir / job.project_id / job.id
            result = _load_result_json(job_dir)
            if result is None:
                raise HTTPException(status_code=400, detail="Job has not produced pipeline output.")

            target_idx = next(
                (i for i, c in enumerate(result.correlations) if c.id == rec.corr_key),
                None,
            )
            if target_idx is None:
                raise HTTPException(status_code=404, detail="Correlation missing in result.")

            corr = result.correlations[target_idx]
            updates: dict[str, Any] = {}
            if payload.var_name is not None and payload.var_name.strip():
                norm_var = to_snake_var_name(payload.var_name, prefix="dc_")
                updates["var_name"] = norm_var
                updates["default_value"] = f"NOT_FOUND_{norm_var}"
            if payload.expression is not None:
                updates["expression"] = payload.expression
            if payload.match_number is not None:
                updates["match_number"] = payload.match_number
            if payload.status is not None:
                if payload.status not in {"approved", "rejected", "needs_review"}:
                    raise HTTPException(status_code=422, detail="Invalid correlation status.")
                updates["status"] = CorrelationStatus(payload.status)

            updated_corr = corr.model_copy(update=updates)

            # Re-validate if expression/match_number changed for a real extractor
            if (
                payload.expression is not None or payload.match_number is not None
            ) and updated_corr.correlation_type == "correlation":
                updated_corr = validate_correlation_edit(
                    updated_corr, result.run1_kept, result.run2_kept
                )
                if payload.status == "approved" and not updated_corr.validated:
                    raise HTTPException(
                        status_code=422,
                        detail="Updated extractor expression failed validation on Run 1/Run 2.",
                    )

            result.correlations[target_idx] = updated_corr
            (job_dir / "result.json").write_text(result.model_dump_json(), encoding="utf-8")

            rec.var_name = updated_corr.var_name
            rec.expression = updated_corr.expression
            rec.match_number = updated_corr.match_number
            rec.validated = updated_corr.validated
            rec.confidence = updated_corr.confidence
            rec.status = updated_corr.status.value
            session.add(rec)
            session.commit()
            session.refresh(rec)

            cfg, _, _ = _load_job_config(job, root_dir)
            match_counts = {
                updated_corr.id: (updated_corr.match_count_run1, updated_corr.match_count_run2)
            }
            return _to_correlation_out(rec, cfg, match_counts)

    @app.post("/api/jobs/{job_id}/correlations", response_model=CorrelationOut, status_code=201)
    def create_correlation(job_id: str, payload: CorrelationCreate) -> CorrelationOut:
        with Session(engine) as session:
            job = session.get(Job, job_id)
            if job is None:
                raise HTTPException(status_code=404, detail="Job not found.")
            job_dir = root_dir / job.project_id / job.id
            result = _load_result_json(job_dir)
            if result is None:
                raise HTTPException(status_code=400, detail="Job has not produced pipeline output.")

            try:
                ext_type = ExtractorType(payload.extractor_type)
            except ValueError as exc:
                raise HTTPException(
                    status_code=422,
                    detail="extractor_type must be JSONPostProcessor, RegexExtractor, or HtmlExtractor.",  # noqa: E501
                ) from exc

            if payload.scope_target not in {"body", "headers"}:
                raise HTTPException(
                    status_code=422, detail="scope_target must be 'body' or 'headers'."
                )

            src_req = next(
                (r for r in result.run1_kept if r.index == payload.source_request_index),
                None,
            )
            if src_req is None:
                raise HTTPException(
                    status_code=422,
                    detail=f"Source request index {payload.source_request_index} not found.",
                )

            raw_var = payload.var_name.strip()
            if not raw_var:
                raise HTTPException(status_code=422, detail="Variable name cannot be empty.")
            var_name = to_snake_var_name(raw_var, prefix="dc_")

            used_in = list(payload.used_in_requests)
            if not used_in and payload.sample_run1:
                needle = payload.sample_run1
                for req in result.run1_kept:
                    if req.index <= src_req.index:
                        continue
                    blob = " ".join(
                        [
                            req.path,
                            req.raw_url,
                            req.body,
                            " ".join(f"{k}={v}" for k, v in req.query_params),
                            " ".join(f"{k}={v}" for k, v in req.form_params),
                            " ".join(f"{k}: {v}" for k, v in req.request_headers.items()),
                        ]
                    )
                    if needle in blob:
                        used_in.append(req.index)

            src_r2 = (
                result.run2_kept[src_req.index]
                if src_req.index < len(result.run2_kept)
                else None
            )
            mc1, mc2 = count_extractor_matches(
                extractor_type=ext_type,
                expression=payload.expression,
                scope_target=payload.scope_target,
                source_req1=src_req,
                source_req2=src_r2,
            )
            corr_id = f"corr_manual_{uuid4().hex[:8]}"
            new_corr = Correlation(
                id=corr_id,
                var_name=var_name,
                correlation_type="correlation",
                source_request_index=src_req.index,
                source_request_label=f"{src_req.method} {src_req.path}",
                extractor_type=ext_type,
                expression=payload.expression,
                match_number=payload.match_number,
                match_count_run1=mc1,
                match_count_run2=mc2,
                default_value=f"NOT_FOUND_{var_name}",
                scope_target=payload.scope_target,
                confidence=1.0,
                validated=True,
                status=CorrelationStatus.APPROVED,
                reason="Manually created correlation.",
                sample_run1=payload.sample_run1,
                sample_run2=payload.sample_run2,
                used_in_requests=used_in,
                context_snippet=src_req.response_data[:200] if src_req.response_data else "",
            )
            if payload.sample_run1 and payload.sample_run2:
                new_corr = validate_correlation_edit(new_corr, result.run1_kept, result.run2_kept)
                # Preserve validated state accurately for manual creation
                if not new_corr.validated:
                    new_corr = new_corr.model_copy(
                        update={
                            "status": CorrelationStatus.NEEDS_REVIEW,
                            "reason": (
                                "Manual extractor did not match both Run 1 and Run 2 samples."
                            ),
                        }
                    )

            result.correlations.append(new_corr)
            cfg, _, _ = _load_job_config(job, root_dir)
            new_result = regenerate_artifacts(result, config=cfg)
            persist_pipeline_outputs(session, job, job_dir, new_result)
            session.refresh(job)

            rec_id = f"{job.id}_{corr_id}"
            rec = session.get(CorrelationRecord, rec_id)
            if rec is None:
                raise HTTPException(
                    status_code=500, detail="Failed to persist created correlation."
                )
            match_counts = {
                new_corr.id: (new_corr.match_count_run1, new_corr.match_count_run2)
            }
            return _to_correlation_out(rec, cfg, match_counts)

    @app.delete("/api/jobs/{job_id}/correlations/{cid}", status_code=204)
    def delete_correlation(job_id: str, cid: str) -> PlainTextResponse:
        with Session(engine) as session:
            job = session.get(Job, job_id)
            if job is None:
                raise HTTPException(status_code=404, detail="Job not found.")
            rec = session.get(CorrelationRecord, cid)
            if rec is None or rec.job_id != job_id:
                raise HTTPException(status_code=404, detail="Correlation not found.")
            job_dir = root_dir / job.project_id / job.id
            result = _load_result_json(job_dir)
            if result is None:
                raise HTTPException(status_code=400, detail="Job has not produced pipeline output.")

            before_len = len(result.correlations)
            result.correlations = [c for c in result.correlations if c.id != rec.corr_key]
            if len(result.correlations) == before_len:
                raise HTTPException(status_code=404, detail="Correlation missing in result.")

            cfg, _, _ = _load_job_config(job, root_dir)
            new_result = regenerate_artifacts(result, config=cfg)
            persist_pipeline_outputs(session, job, job_dir, new_result)
        return PlainTextResponse("", status_code=204)

    @app.post("/api/jobs/{job_id}/regenerate", response_model=JobResponse)
    def regenerate_job(job_id: str) -> JobResponse:
        with Session(engine) as session:
            job = session.get(Job, job_id)
            if job is None:
                raise HTTPException(status_code=404, detail="Job not found.")
            job_dir = root_dir / job.project_id / job.id
            result = _load_result_json(job_dir)
            if result is None:
                raise HTTPException(status_code=400, detail="Job has no pipeline result yet.")

            cfg, _, _ = _load_job_config(job, root_dir)
            new_result = regenerate_artifacts(result, config=cfg)
            persist_pipeline_outputs(session, job, job_dir, new_result)
            job.status = "done"
            session.add(job)
            session.commit()
            session.refresh(job)
            return _build_job_response(session, job, root_dir)

    @app.get("/api/jobs/{job_id}/suggest-inputs", response_model=list[UserInputRow])
    def suggest_job_inputs(job_id: str) -> list[UserInputRow]:
        """Detect differing form/query/path values without server sources for input preview."""
        with Session(engine) as session:
            job = session.get(Job, job_id)
            if job is None:
                raise HTTPException(status_code=404, detail="Job not found.")
            if job.mode != ReadinessMode.FULL.value:
                return []
            job_dir = root_dir / job.project_id / job.id
            result = _load_result_json(job_dir)
            if result is not None:
                return _extract_suggested_inputs_from_result(result)

            settings_yaml = root_dir / "config.override.yaml"
            cfg, existing_inputs, restored = _config_from_job_json(
                job.config_json,
                base_yaml=settings_yaml if settings_yaml.exists() else None,
            )
            r1 = rebuild_requests(parse_jtl(job_dir / "run1.xml"), 1)
            r2_path = job_dir / "run2.xml"
            r2 = rebuild_requests(parse_jtl(r2_path), 2) if r2_path.exists() else r1
            k1_pre, f1 = filter_requests(r1, cfg.filters, recompute_think_times=False)
            k2_pre, f2 = filter_requests(r2, cfg.filters, recompute_think_times=False)
            k1, _, k2, _ = _apply_restored_and_reindex(
                r1, r2, k1_pre, f1, k2_pre, f2, restored or None
            )
            al = align_runs(k1, k2, cfg.alignment)
            if not al.passed:
                return []
            raw_diffs = diff_aligned_pairs(
                al.pairs, cfg.diff, existing_inputs, apply_short_filter=False
            )
            diffs, _ = find_sources(
                raw_diffs,
                al.pairs,
                cfg.diff,
                allowed_encodings=cfg.correlation.check_encodings,
                corr_settings=cfg.correlation,
            )
            req_by_idx = {req.index: req for req in k1}
            return _diffs_to_input_suggestions(
                diffs,
                req_by_idx,
                aligned_pairs=al.pairs,
                existing_inputs=existing_inputs,
            )

    @app.put("/api/jobs/{job_id}/parameters", response_model=JobResponse)
    def update_job_parameters(
        job_id: str, payload: ParametersUpdatePayload
    ) -> JobResponse:
        """Update user input parameters and parameterization mode (csv or udv) and rebuild JMX."""
        if payload.param_mode not in {"csv", "udv"}:
            raise HTTPException(status_code=422, detail="param_mode must be 'csv' or 'udv'.")
        with Session(engine) as session:
            job = session.get(Job, job_id)
            if job is None:
                raise HTTPException(status_code=404, detail="Job not found.")
            cfg_dict = json.loads(job.config_json) if job.config_json else {}
            cleaned_inputs = [
                r.model_dump() for r in payload.user_inputs if r.field.strip() and r.run1_value
            ]
            cfg_dict["user_inputs"] = cleaned_inputs
            cfg_dict["param_mode"] = payload.param_mode
            job.config_json = json.dumps(cfg_dict)

            job_dir = root_dir / job.project_id / job.id
            result = _load_result_json(job_dir)
            if result is not None:
                result.metadata["user_inputs"] = cleaned_inputs
                cfg, _, _ = _load_job_config(job, root_dir)
                new_result = regenerate_artifacts(result, config=cfg)
                persist_pipeline_outputs(session, job, job_dir, new_result)
            else:
                session.add(job)
                session.commit()
            session.refresh(job)
            return _build_job_response(session, job, root_dir)

    @app.post("/api/jobs/{job_id}/correlations/{cid}/promote", response_model=JobResponse)
    def promote_correlation_to_parameter(job_id: str, cid: str) -> JobResponse:
        """Convert an unknown/review diff item into a user-input Parameter and regenerate JMX."""
        with Session(engine) as session:
            job = session.get(Job, job_id)
            if job is None:
                raise HTTPException(status_code=404, detail="Job not found.")
            rec = session.get(CorrelationRecord, cid)
            if rec is None or rec.job_id != job_id:
                raise HTTPException(status_code=404, detail="Correlation item not found.")
            job_dir = root_dir / job.project_id / job.id
            result = _load_result_json(job_dir)
            if result is None:
                raise HTTPException(status_code=400, detail="Job has no pipeline result yet.")

            where = ""
            used = json.loads(rec.used_in_json)
            if used:
                req = next((r for r in result.run1_kept if r.index == used[0]), None)
                if req is not None:
                    where = f"{req.method} {req.path}"

            cfg_dict = json.loads(job.config_json) if job.config_json else {}
            existing_inputs = list(cfg_dict.get("user_inputs", []))
            param_field = to_param_var_name(rec.var_name)
            if not any(
                u.get("field") in {rec.var_name, param_field}
                and u.get("run1_value") == rec.sample_run1
                for u in existing_inputs
            ):
                existing_inputs.append(
                    UserInputRow(
                        field=param_field,
                        run1_value=rec.sample_run1,
                        run2_value=rec.sample_run2,
                        where_used=where,
                    ).model_dump()
                )
            cfg_dict["user_inputs"] = existing_inputs
            job.config_json = json.dumps(cfg_dict)
            result.metadata["user_inputs"] = existing_inputs

            cfg, _, _ = _load_job_config(job, root_dir)
            new_result = regenerate_artifacts(result, config=cfg)
            persist_pipeline_outputs(session, job, job_dir, new_result)
            session.refresh(job)
            return _build_job_response(session, job, root_dir)

    @app.post("/api/jobs/{job_id}/filtered/restore", response_model=JobResponse)
    def restore_filtered_request(job_id: str, payload: RestoreFilteredRequest) -> JobResponse:
        with Session(engine) as session:
            job = session.get(Job, job_id)
            if job is None:
                raise HTTPException(status_code=404, detail="Job not found.")
            cfg_dict = json.loads(job.config_json) if job.config_json else {}
            restored = set(cfg_dict.get("restored_run1_indices", []))
            restored.add(payload.request_index)
            cfg_dict["restored_run1_indices"] = sorted(restored)
            job.config_json = json.dumps(cfg_dict)
            session.add(job)
            session.commit()
            session.refresh(job)
            # Re-run pipeline synchronously or enqueue; enqueue keeps progress consistent
            job.status = "running"
            job.stage = "Queued"
            session.add(job)
            session.commit()
            app.state.worker.enqueue(job_id)
            return _build_job_response(session, job, root_dir)

    @app.post("/api/jobs/{job_id}/transactions/move", response_model=JobResponse)
    def move_transaction_request(job_id: str, payload: TransactionMoveRequest) -> JobResponse:
        with Session(engine) as session:
            job = session.get(Job, job_id)
            if job is None:
                raise HTTPException(status_code=404, detail="Job not found.")
            job_dir = root_dir / job.project_id / job.id
            result = _load_result_json(job_dir)
            if result is None:
                raise HTTPException(status_code=400, detail="Job has no pipeline result.")

            ok, msg, updated_txs = validate_transaction_move(
                result.transactions,
                result.correlations,
                payload.request_index,
                payload.target_tx_id,
            )
            if not ok:
                raise HTTPException(status_code=422, detail=msg)

            result.transactions = updated_txs
            cfg, _, _ = _load_job_config(job, root_dir)
            new_result = regenerate_artifacts(result, config=cfg)
            persist_pipeline_outputs(session, job, job_dir, new_result)
            session.refresh(job)
            return _build_job_response(session, job, root_dir)

    @app.post("/api/jobs/{job_id}/transactions", response_model=JobResponse, status_code=201)
    def create_transaction(job_id: str, payload: TransactionCreate) -> JobResponse:
        clean_name = payload.name.strip()
        if not clean_name:
            raise HTTPException(status_code=422, detail="Transaction name cannot be empty.")
        with Session(engine) as session:
            job = session.get(Job, job_id)
            if job is None:
                raise HTTPException(status_code=404, detail="Job not found.")
            job_dir = root_dir / job.project_id / job.id
            result = _load_result_json(job_dir)
            if result is None:
                raise HTTPException(status_code=400, detail="Job has no pipeline result.")

            new_tx = Transaction(
                id=f"tx_{uuid4().hex[:8]}",
                name=clean_name,
                request_indices=[],
                sampler_names={},
            )
            result.transactions.append(new_tx)
            cfg, _, _ = _load_job_config(job, root_dir)
            new_result = regenerate_artifacts(result, config=cfg)
            persist_pipeline_outputs(session, job, job_dir, new_result)
            session.refresh(job)
            return _build_job_response(session, job, root_dir)

    @app.patch("/api/jobs/{job_id}/transactions/{tx_id}", response_model=JobResponse)
    def rename_transaction(
        job_id: str, tx_id: str, payload: TransactionRenameRequest
    ) -> JobResponse:
        with Session(engine) as session:
            job = session.get(Job, job_id)
            if job is None:
                raise HTTPException(status_code=404, detail="Job not found.")
            job_dir = root_dir / job.project_id / job.id
            result = _load_result_json(job_dir)
            if result is None:
                raise HTTPException(status_code=400, detail="Job has no pipeline result.")

            found = False
            for idx, tx in enumerate(result.transactions):
                if tx.id == tx_id:
                    result.transactions[idx] = tx.model_copy(update={"name": payload.name.strip()})
                    found = True
                    break
            if not found:
                raise HTTPException(status_code=404, detail="Transaction not found.")

            cfg, _, _ = _load_job_config(job, root_dir)
            new_result = regenerate_artifacts(result, config=cfg)
            persist_pipeline_outputs(session, job, job_dir, new_result)
            session.refresh(job)
            return _build_job_response(session, job, root_dir)

    @app.delete("/api/jobs/{job_id}/transactions/{tx_id}", response_model=JobResponse)
    def delete_transaction(job_id: str, tx_id: str) -> JobResponse:
        with Session(engine) as session:
            job = session.get(Job, job_id)
            if job is None:
                raise HTTPException(status_code=404, detail="Job not found.")
            job_dir = root_dir / job.project_id / job.id
            result = _load_result_json(job_dir)
            if result is None:
                raise HTTPException(status_code=400, detail="Job has no pipeline result.")

            target_idx = next(
                (i for i, tx in enumerate(result.transactions) if tx.id == tx_id),
                None,
            )
            if target_idx is None:
                raise HTTPException(status_code=404, detail="Transaction not found.")
            if len(result.transactions) <= 1 and result.transactions[target_idx].request_indices:
                raise HTTPException(
                    status_code=422,
                    detail="Cannot delete the only remaining transaction containing samplers.",
                )

            victim = result.transactions[target_idx]
            remaining = [tx for i, tx in enumerate(result.transactions) if i != target_idx]
            if victim.request_indices and remaining:
                # Merge samplers into preceding transaction (or first) to preserve request order
                merge_pos = max(0, target_idx - 1)
                receiver = remaining[merge_pos]
                merged_indices = (
                    receiver.request_indices + victim.request_indices
                    if target_idx > 0
                    else victim.request_indices + receiver.request_indices
                )
                merged_names = {**receiver.sampler_names, **victim.sampler_names}
                remaining[merge_pos] = receiver.model_copy(
                    update={"request_indices": merged_indices, "sampler_names": merged_names}
                )

            result.transactions = remaining
            cfg, _, _ = _load_job_config(job, root_dir)
            new_result = regenerate_artifacts(result, config=cfg)
            persist_pipeline_outputs(session, job, job_dir, new_result)
            session.refresh(job)
            return _build_job_response(session, job, root_dir)

    @app.get("/api/jobs/{job_id}/download/{filename}")
    def download_artifact(job_id: str, filename: str) -> FileResponse:
        allowed = {"final.jmx", "users.csv", "report.html", "report.csv", "bundle.zip"}
        if filename not in allowed:
            raise HTTPException(status_code=404, detail=f"Unsupported artifact: {filename}")
        with Session(engine) as session:
            art = session.exec(
                select(Artifact).where(Artifact.job_id == job_id, Artifact.kind == filename)
            ).first()
            if art is None or not Path(art.path).exists():
                raise HTTPException(status_code=404, detail="Artifact not found.")
            media_types = {
                "final.jmx": "application/xml",
                "users.csv": "text/csv",
                "report.html": "text/html",
                "report.csv": "text/csv",
                "bundle.zip": "application/zip",
            }
            dl_name = Path(art.path).name if filename == "users.csv" else filename
            return FileResponse(
                path=art.path,
                filename=dl_name,
                media_type=media_types[filename],
            )

    @app.delete("/api/jobs/{job_id}", status_code=204)
    def delete_job(job_id: str) -> PlainTextResponse:
        with Session(engine) as session:
            job = session.get(Job, job_id)
            if job is None:
                raise HTTPException(status_code=404, detail="Job not found.")
            job_dir = root_dir / job.project_id / job.id
            for model_cls in (Artifact, CorrelationRecord, ParameterRecord):
                for row in session.exec(select(model_cls).where(model_cls.job_id == job_id)).all():
                    session.delete(row)
            session.delete(job)
            session.commit()
            shutil.rmtree(job_dir, ignore_errors=True)
        return PlainTextResponse("", status_code=204)

    @app.get("/api/settings/default", response_model=DefaultSettingsPayload)
    def get_default_settings() -> DefaultSettingsPayload:
        override_yaml = root_dir / "config.override.yaml"
        if override_yaml.exists():
            return DefaultSettingsPayload(yaml_text=override_yaml.read_text(encoding="utf-8"))
        default_yaml = Path(__file__).resolve().parent.parent / "config.default.yaml"
        return DefaultSettingsPayload(yaml_text=default_yaml.read_text(encoding="utf-8"))

    @app.get("/api/settings/parsed")
    def get_parsed_settings() -> dict[str, Any]:
        return _get_effective_config(root_dir).model_dump()

    @app.put("/api/settings/default", response_model=DefaultSettingsPayload)
    def update_default_settings(payload: DefaultSettingsPayload) -> DefaultSettingsPayload:
        try:
            parsed = yaml.safe_load(payload.yaml_text)
            if not isinstance(parsed, dict):
                raise ValueError("YAML root must be a mapping.")
            CorrelateConfig.model_validate(parsed)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Invalid YAML config: {exc}") from exc
        override_yaml = root_dir / "config.override.yaml"
        override_yaml.write_text(payload.yaml_text, encoding="utf-8")
        return DefaultSettingsPayload(yaml_text=payload.yaml_text)

    @app.delete("/api/data", status_code=204)
    def purge_all_data() -> PlainTextResponse:
        with Session(engine) as session:
            for model_cls in (Artifact, CorrelationRecord, ParameterRecord, Job, Project):
                for row in session.exec(select(model_cls)).all():
                    session.delete(row)
            session.commit()
        for child in root_dir.iterdir():
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
        return PlainTextResponse("", status_code=204)

    # Mount built React frontend if available (Milestone 6)
    dist_dir = Path(
        os.environ.get(
            "CORRELATEIQ_WEB_DIST",
            str(Path(__file__).resolve().parent.parent / "web" / "dist"),
        )
    )
    if dist_dir.exists() and (dist_dir / "index.html").exists():
        assets_dir = dist_dir / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str) -> FileResponse:
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="API endpoint not found.")
            candidate = dist_dir / full_path
            if full_path and candidate.is_file():
                return FileResponse(str(candidate))
            return FileResponse(
                str(dist_dir / "index.html"),
                headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
            )

    return app


def _diffs_to_input_suggestions(
    diffs: list[Any],
    req_by_idx: dict[int, Any],
    *,
    aligned_pairs: list[Any] | None = None,
    existing_inputs: list[UserInputRow] | None = None,
) -> list[UserInputRow]:
    """Extract likely JSON/form/query/path user input candidates (including static login fields)."""
    suggestions: list[UserInputRow] = []
    seen: set[tuple[str, str, str]] = set()
    existing_keys = {
        (u.field.strip().lower(), u.run1_value) for u in (existing_inputs or [])
    }
    for d in diffs:
        if d.ignore_reason == "Value is in ignore_values list":
            continue
        if d.classification not in {DiffClassification.UNKNOWN, DiffClassification.USER_INPUT}:
            continue
        if d.location not in {
            ValueLocation.BODY_FORM,
            ValueLocation.BODY_JSON,
            ValueLocation.QUERY,
            ValueLocation.PATH,
        }:
            continue
        # For non-form locations, respect short ignore_reason; always surface form/JSON inputs >= 2
        if d.ignored and d.location not in {ValueLocation.BODY_FORM, ValueLocation.BODY_JSON}:
            continue
        if max(len(d.run1_value), len(d.run2_value)) < 2:
            continue
        if (d.field_name.strip().lower(), d.run1_value) in existing_keys:
            continue
        key = (d.field_name, d.run1_value, d.run2_value)
        if key in seen:
            continue
        seen.add(key)
        req = req_by_idx.get(d.run1_request_index)
        where = f"{req.method} {req.path}" if req is not None else ""
        suggestions.append(
            UserInputRow(
                field=d.field_name,
                run1_value=d.run1_value,
                run2_value=d.run2_value,
                where_used=where,
            )
        )

    if aligned_pairs:
        for cand in collect_static_input_candidates(aligned_pairs, existing_inputs):
            key = (cand.field, cand.run1_value, cand.run2_value)
            if key not in seen:
                seen.add(key)
                suggestions.append(cand)
    return suggestions


def _extract_suggested_inputs_from_result(result: PipelineResult) -> list[UserInputRow]:
    req_by_idx = {r.index: r for r in result.run1_kept}
    existing_inputs = [
        UserInputRow.model_validate(u) for u in result.metadata.get("user_inputs", [])
    ]
    return _diffs_to_input_suggestions(
        [d for d in result.diffs if d.classification == DiffClassification.UNKNOWN],
        req_by_idx,
        aligned_pairs=result.alignment.pairs if result.alignment else None,
        existing_inputs=existing_inputs,
    )


def _build_job_response(session: Session, job: Job, root_dir: Path) -> JobResponse:
    r1 = (
        ReadinessReport.model_validate_json(job.readiness_run1_json)
        if job.readiness_run1_json and job.readiness_run1_json != "{}"
        else None
    )
    r2 = (
        ReadinessReport.model_validate_json(job.readiness_run2_json)
        if job.readiness_run2_json and job.readiness_run2_json != "{}"
        else None
    )
    summary = (
        JobSummary.model_validate_json(job.summary_json)
        if job.summary_json and job.summary_json != "{}"
        else None
    )
    cfg_dict = json.loads(job.config_json) if job.config_json else {}
    cfg, _, _ = _load_job_config(job, root_dir)

    artifacts = [
        a.kind for a in session.exec(select(Artifact).where(Artifact.job_id == job.id)).all()
    ]
    param_rows = session.exec(
        select(ParameterRecord).where(ParameterRecord.job_id == job.id)
    ).all()
    params_out: list[ParameterOut] = []
    for p in param_rows:
        r1_disp, _ = _mask_display(p.run1_value, p.field, cfg)
        r2_disp, _ = _mask_display(p.run2_value, p.field, cfg)
        params_out.append(
            ParameterOut(
                id=p.id,
                field=p.field,
                run1_value=r1_disp,
                run2_value=r2_disp,
                used_in_requests=json.loads(p.used_in_json),
                reason=p.reason,
            )
        )

    job_dir = root_dir / job.project_id / job.id
    result = _load_result_json(job_dir)
    filtered_out: list[FilteredItemOut] = []
    alignment = None
    transactions = []
    users_csv_preview = ""
    suggested_inputs: list[UserInputRow] = []
    if result is not None:
        filtered_out = [
            FilteredItemOut(
                index=f.request.index,
                method=f.request.method,
                url=f.request.raw_url or f.request.path,
                path=f.request.path,
                rule=f.rule,
                reason=f.reason,
                content_type=f.request.response_content_type,
            )
            for f in result.filtered_run1
        ]
        alignment = result.alignment
        transactions = result.transactions
        users_csv_preview = result.users_csv
        suggested_inputs = _extract_suggested_inputs_from_result(result)

    raw_mode = str(cfg_dict.get("param_mode") or cfg.parameterization.mode)
    norm_mode = raw_mode if raw_mode in {"csv", "udv"} else "csv"

    has_recorded_jmx = (
        bool(cfg_dict.get("has_recorded_jmx")) or (job_dir / "recorded.jmx").is_file()
    )
    rec_matched = (
        int(result.metadata["recorded_jmx_matched"])
        if result is not None and "recorded_jmx_matched" in result.metadata
        else None
    )
    rec_total = (
        int(result.metadata["recorded_jmx_samplers_total"])
        if result is not None and "recorded_jmx_samplers_total" in result.metadata
        else None
    )

    return JobResponse(
        id=job.id,
        project_id=job.project_id,
        status=job.status,
        stage=job.stage,
        mode=job.mode,
        created_at=job.created_at,
        error_message=job.error_message,
        readiness_run1=r1,
        readiness_run2=r2,
        summary=summary,
        config=cfg_dict,
        filtered=filtered_out,
        alignment=alignment,
        parameters=params_out,
        param_mode=norm_mode,
        suggested_inputs=suggested_inputs,
        transactions=transactions,
        users_csv_preview=users_csv_preview,
        artifacts=artifacts,
        has_recorded_jmx=has_recorded_jmx,
        recorded_jmx_matched=rec_matched,
        recorded_jmx_samplers_total=rec_total,
    )


app = create_app()
