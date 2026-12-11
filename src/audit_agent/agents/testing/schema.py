"""Structured output contract of the testing agent.

The testing skill reserves `critical` for security or data-loss issues, which
belong to the security dimension, so the severity vocabulary stops at `high`.
"""

from typing import Literal

from pydantic import BaseModel, Field

from audit_agent.agents.findings_schema import ReviewFinding

TestingSeverity = Literal["high", "medium", "low"]


class TestingFinding(ReviewFinding):
    """A coverage, test-quality or CI/feedback finding."""

    __test__ = False  # not a pytest test class

    severity: TestingSeverity


class TestingReview(BaseModel):
    """Final answer of the testing agent for one snapshot."""

    __test__ = False  # not a pytest test class

    summary: str = Field(min_length=1, max_length=2_000)
    findings: list[TestingFinding] = Field(default_factory=list, max_length=200)
