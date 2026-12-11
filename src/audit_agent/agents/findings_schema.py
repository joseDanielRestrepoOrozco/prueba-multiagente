"""Shared schema pieces for repository review agents.

Every dimension returns the same finding shape; only the severity vocabulary
changes. Keeping the common fields here keeps the native JSON schemas aligned
and the persistence mapping uniform.
"""

from pydantic import BaseModel, Field, model_validator


class ReviewFinding(BaseModel):
    """Fields shared by every dimension's finding."""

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
    def _check_line_range(self) -> "ReviewFinding":
        if self.line_end is not None and self.line_end < self.line_start:
            raise ValueError("line_end must be greater than or equal to line_start")
        return self
