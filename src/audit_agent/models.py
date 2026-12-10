from datetime import UTC, datetime
from enum import StrEnum
from uuid import uuid4

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    """Return a timezone-aware UTC timestamp.

    SQLModel 0.0.50+ uses a UTC-aware datetime type by default and rejects
    naive values on bind.
    """

    return datetime.now(UTC)


class RunStatus(StrEnum):
    queued = "queued"
    running = "running"
    completed = "completed"
    failed = "failed"
    partial = "partial"


class Severity(StrEnum):
    critical = "critical"
    high = "high"
    medium = "medium"
    low = "low"
    info = "info"


class Dimension(StrEnum):
    security = "security"
    quality = "quality"
    testing = "testing"


class AuditRun(SQLModel, table=True):
    __tablename__ = "audit_runs"
    __table_args__ = (
        UniqueConstraint(
            "repo_full_name",
            "commit_sha",
            name="uq_audit_runs_repo_sha",
        ),
    )

    id: str = Field(default_factory=lambda: str(uuid4()), primary_key=True)
    repo_full_name: str = Field(index=True)
    commit_sha: str = Field(index=True)
    ref: str = "refs/heads/agent-audit"
    status: RunStatus = Field(default=RunStatus.queued, index=True)

    attempts: int = 0
    max_attempts: int = 3

    created_at: datetime = Field(default_factory=utcnow, index=True)
    started_at: datetime | None = None
    finished_at: datetime | None = None

    locked_at: datetime | None = None
    heartbeat_at: datetime | None = None
    worker_id: str | None = None
    last_error: str | None = None

    summary: str | None = None
    findings_count: int = 0

    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0


class RunEvent(SQLModel, table=True):
    __tablename__ = "run_events"

    id: int | None = Field(default=None, primary_key=True)
    run_id: str = Field(foreign_key="audit_runs.id", index=True)
    created_at: datetime = Field(default_factory=utcnow, index=True)
    level: str = "info"
    stage: str
    message: str
    data_json: str | None = None


class Finding(SQLModel, table=True):
    __tablename__ = "findings"
    __table_args__ = (
        UniqueConstraint(
            "run_id",
            "fingerprint",
            name="uq_findings_run_fingerprint",
        ),
    )

    id: str = Field(default_factory=lambda: str(uuid4()), primary_key=True)
    run_id: str = Field(foreign_key="audit_runs.id", index=True)
    dimension: Dimension = Field(index=True)
    severity: Severity = Field(index=True)
    rule_id: str | None = None

    title: str
    file_path: str = Field(index=True)
    line_start: int
    line_end: int | None = None
    evidence: str
    root_cause: str
    impact: str
    remediation: str

    confidence: float = 0.5
    evidence_verified: bool = False
    fingerprint: str = Field(index=True)
    created_at: datetime = Field(default_factory=utcnow, index=True)
