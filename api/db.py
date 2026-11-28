"""SQLite database models and session helpers via SQLModel."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlmodel import Field, Session, SQLModel, create_engine


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return uuid4().hex[:12]


class Project(SQLModel, table=True):
    """Project grouping one or more correlation jobs."""

    id: str = Field(default_factory=_new_id, primary_key=True)
    name: str
    created_at: datetime = Field(default_factory=_utcnow)


class Job(SQLModel, table=True):
    """Single two-run JTL correlation job."""

    id: str = Field(default_factory=_new_id, primary_key=True)
    project_id: str = Field(foreign_key="project.id", index=True)
    # uploaded | validated | configured | running | review | done | failed
    status: str = Field(default="uploaded")
    stage: str = Field(default="")
    mode: str = Field(default="REJECT")  # FULL|REJECT
    config_json: str = Field(default="{}")
    readiness_run1_json: str = Field(default="{}")
    readiness_run2_json: str = Field(default="{}")
    summary_json: str = Field(default="{}")
    error_message: str = Field(default="")
    created_at: datetime = Field(default_factory=_utcnow)


class Artifact(SQLModel, table=True):
    """Generated output artifact stored on disk."""

    id: int | None = Field(default=None, primary_key=True)
    job_id: str = Field(foreign_key="job.id", index=True)
    kind: str  # final.jmx | users.csv | report.html | report.csv | bundle.zip
    path: str


class CorrelationRecord(SQLModel, table=True):
    """Persisted correlation / review candidate for a job."""

    id: str = Field(default_factory=_new_id, primary_key=True)
    job_id: str = Field(foreign_key="job.id", index=True)
    corr_key: str  # engine Correlation.id
    var_name: str
    correlation_type: str = "correlation"
    source_request: str = ""
    source_request_index: int | None = None
    expression: str = ""
    extractor_type: str = ""
    match_number: int = 1
    scope_target: str = "body"
    confidence: float = 0.0
    validated: bool = False
    status: str = "needs_review"
    reason: str = ""
    sample_run1: str = ""
    sample_run2: str = ""
    used_in_json: str = "[]"
    context_snippet: str = ""
    suggested_function: str = ""


class ParameterRecord(SQLModel, table=True):
    """Persisted CSV Data Set parameter for a job."""

    id: str = Field(default_factory=_new_id, primary_key=True)
    job_id: str = Field(foreign_key="job.id", index=True)
    field: str
    run1_value: str
    run2_value: str
    used_in_json: str = "[]"
    reason: str = ""


def get_data_dir() -> Path:
    """Return configured local storage root directory."""
    return Path(os.environ.get("CORRELATEIQ_DATA_DIR", "./data")).resolve()


def create_db_engine(data_dir: Path | None = None) -> Any:
    """Create SQLite SQLModel engine inside `data_dir`."""
    root = data_dir or get_data_dir()
    root.mkdir(parents=True, exist_ok=True)
    db_path = root / "correlateiq.db"
    return create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False},
    )


def init_db(engine: Any) -> None:
    """Create all database tables if they do not exist."""
    SQLModel.metadata.create_all(engine)


def get_session(engine: Any) -> Session:
    """Open a new SQLModel session."""
    return Session(engine)
