"""Structured output contract of the security agent.

These models are the only shape the model may return. They are deliberately
flat and bounded so the JSON schema stays within the provider's structured
output limits and so no finding can carry unbounded text into storage.
"""

from typing import Literal

from pydantic import BaseModel, Field, model_validator

SecuritySeverity = Literal["critical", "high", "medium", "low"]


class AgentFinding(BaseModel):
    """A single security finding with snapshot-verifiable evidence."""

    severity: SecuritySeverity
    rule_id: str | None = Field(
        default=None,
        max_length=64,
        description="Short stable identifier, for example 'eval-use'.",
    )
    title: str = Field(min_length=1, max_length=200)
    file_path: str = Field(
        min_length=1,
        max_length=500,
        description="Repository-relative path exactly as returned by the tools.",
    )
    line_start: int = Field(ge=1)
    line_end: int | None = Field(default=None, ge=1)
    evidence: str = Field(
        min_length=1,
        max_length=600,
        description="Code snippet copied from the cited lines, without line numbers.",
    )
    root_cause: str = Field(min_length=1, max_length=1_000)
    impact: str = Field(min_length=1, max_length=1_000)
    remediation: str = Field(min_length=1, max_length=1_000)
    confidence: float = Field(ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _check_line_range(self) -> "AgentFinding":
        if self.line_end is not None and self.line_end < self.line_start:
            raise ValueError("line_end must be greater than or equal to line_start")
        return self


class SecurityReview(BaseModel):
    """Final answer of the security agent for one snapshot."""

    summary: str = Field(min_length=1, max_length=2_000)
    findings: list[AgentFinding] = Field(default_factory=list, max_length=200)
