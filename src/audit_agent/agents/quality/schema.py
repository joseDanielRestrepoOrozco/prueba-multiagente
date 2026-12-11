"""Structured output contract of the quality agent.

The quality skill reserves `critical` for security or data-loss issues, which
belong to the security dimension, so the severity vocabulary stops at `high`.
"""

from typing import Literal

from pydantic import BaseModel, Field

from audit_agent.agents.findings_schema import ReviewFinding

QualitySeverity = Literal["high", "medium", "low"]


class QualityFinding(ReviewFinding):
    """A design, correctness, performance or maintainability finding."""

    severity: QualitySeverity


class QualityReview(BaseModel):
    """Final answer of the quality agent for one snapshot."""

    summary: str = Field(min_length=1, max_length=2_000)
    findings: list[QualityFinding] = Field(default_factory=list, max_length=200)
