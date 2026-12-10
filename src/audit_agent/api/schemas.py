from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from audit_agent.domain.enums import Dimension, RunStatus, Severity


class RunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repo_full_name: str = Field(
        pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$",
        examples=["acme/payments-api"],
    )
    commit_sha: str = Field(
        min_length=7,
        max_length=64,
        pattern=r"^[0-9a-fA-F]+$",
        examples=["0123456789abcdef0123456789abcdef01234567"],
    )
    ref: str = Field(default="refs/heads/agent-audit", max_length=255)

    @field_validator("repo_full_name")
    @classmethod
    def reject_path_tricks(cls, value: str) -> str:
        if ".." in value:
            raise ValueError("repository name must not contain '..'")
        return value


class RunUsage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0


class RunRead(BaseModel):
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
    summary: str | None
    findings_count: int
    last_error: str | None
    usage: RunUsage


class RunEventRead(BaseModel):
    id: int
    created_at: datetime
    level: str
    stage: str
    message: str
    data: dict[str, Any] | None = None


class FindingRead(BaseModel):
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
    created_at: datetime
