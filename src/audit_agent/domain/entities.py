from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import uuid4

from audit_agent.domain.enums import Dimension, RunStatus, Severity
from audit_agent.domain.time import utcnow


@dataclass(slots=True)
class AuditRun:
    id: str
    repo_full_name: str
    commit_sha: str
    ref: str
    status: RunStatus
    attempts: int
    max_attempts: int
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    locked_at: datetime | None
    heartbeat_at: datetime | None
    worker_id: str | None
    last_error: str | None
    summary: str | None
    findings_count: int
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float

    @classmethod
    def new(
        cls,
        repo_full_name: str,
        commit_sha: str,
        ref: str,
        max_attempts: int,
    ) -> "AuditRun":
        return cls(
            id=str(uuid4()),
            repo_full_name=repo_full_name,
            commit_sha=commit_sha,
            ref=ref,
            status=RunStatus.queued,
            attempts=0,
            max_attempts=max_attempts,
            created_at=utcnow(),
            started_at=None,
            finished_at=None,
            locked_at=None,
            heartbeat_at=None,
            worker_id=None,
            last_error=None,
            summary=None,
            findings_count=0,
            prompt_tokens=0,
            completion_tokens=0,
            cost_usd=0.0,
        )


@dataclass(slots=True)
class Finding:
    id: str
    run_id: str
    dimension: Dimension
    severity: Severity
    rule_id: str | None
    title: str
    file_path: str
    line_start: int
    line_end: int | None
    evidence: str
    root_cause: str
    impact: str
    remediation: str
    confidence: float
    evidence_verified: bool
    fingerprint: str
    created_at: datetime

    @classmethod
    def new(
        cls,
        *,
        run_id: str,
        dimension: Dimension,
        severity: Severity,
        rule_id: str | None,
        title: str,
        file_path: str,
        line_start: int,
        line_end: int | None,
        evidence: str,
        root_cause: str,
        impact: str,
        remediation: str,
        confidence: float,
        evidence_verified: bool,
        fingerprint: str,
    ) -> "Finding":
        return cls(
            id=str(uuid4()),
            run_id=run_id,
            dimension=dimension,
            severity=severity,
            rule_id=rule_id,
            title=title,
            file_path=file_path,
            line_start=line_start,
            line_end=line_end,
            evidence=evidence,
            root_cause=root_cause,
            impact=impact,
            remediation=remediation,
            confidence=confidence,
            evidence_verified=evidence_verified,
            fingerprint=fingerprint,
            created_at=utcnow(),
        )


@dataclass(slots=True)
class RunEvent:
    run_id: str
    stage: str
    message: str
    level: str = "info"
    data: dict[str, Any] | None = None
    id: int | None = None
    created_at: datetime = field(default_factory=utcnow)
