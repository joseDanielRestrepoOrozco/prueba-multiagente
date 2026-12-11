"""Structured output contract of the security agent.

These models are the only shape the model may return. They are deliberately
flat and bounded so the JSON schema stays within the provider's structured
output limits and so no finding can carry unbounded text into storage.
"""

from typing import Literal

from pydantic import BaseModel, Field

from audit_agent.agents.findings_schema import ReviewFinding

SecuritySeverity = Literal["critical", "high", "medium", "low"]


class AgentFinding(ReviewFinding):
    """A single security finding with snapshot-verifiable evidence."""

    severity: SecuritySeverity


class SecurityReview(BaseModel):
    """Final answer of the security agent for one snapshot."""

    summary: str = Field(min_length=1, max_length=2_000)
    findings: list[AgentFinding] = Field(default_factory=list, max_length=200)
