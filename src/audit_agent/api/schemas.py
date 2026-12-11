from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_core import PydanticCustomError

from audit_agent.domain.enums import Dimension, RunStatus, Severity
from audit_agent.domain.findings import safe_relative_path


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
    paths: list[str] = Field(default_factory=list, max_length=200)

    @field_validator("paths")
    @classmethod
    def normalize_paths(cls, values: list[str]) -> list[str]:
        normalized: list[str] = []
        for value in values:
            candidate = value.replace("\\", "/").strip()
            if not candidate:
                continue
            if candidate.startswith("/"):
                raise PydanticCustomError("invalid_path", "paths must be repository-relative")
            relative = safe_relative_path(candidate)
            if relative is None or not relative:
                raise PydanticCustomError(
                    "invalid_path",
                    "paths must be repository-relative and must not contain '..'",
                )
            relative = "/".join(part for part in relative.split("/") if part not in ("", "."))
            if not relative:
                continue
            if len(relative) > 500:
                raise PydanticCustomError(
                        "invalid_path",
                        "each path must be at most 500 characters",
                    )
            if relative not in normalized:
                normalized.append(relative)
        if values and not normalized:
            raise PydanticCustomError("invalid_path", "paths must contain a relative path")
        if len(normalized) > 200:
            raise PydanticCustomError("invalid_path", "at most 200 paths are allowed")
        return normalized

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


class UsageAuditRead(BaseModel):
    runs: int
    completed: int
    failed: int
    partial: int
    findings: int
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float


class UsageChatRead(BaseModel):
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float


class UsageProjectionRead(BaseModel):
    runs_per_month: int
    projected_audit_cost_usd: float


class UsageRead(BaseModel):
    """Aggregated cost for a window plus estimated projections.

    Projections apply the observed average cost per run to other volumes; they
    are estimates, not a billing guarantee.
    """

    window_days: int
    audit: UsageAuditRead
    chat: UsageChatRead
    cost_per_run_usd: float
    projections: list[UsageProjectionRead]
    projected_chat_cost_usd: float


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
