import hashlib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import PurePosixPath

from audit_agent.domain.entities import Finding
from audit_agent.domain.enums import Dimension, Severity

SEVERITY_RANK: dict[Severity, int] = {
    Severity.critical: 0,
    Severity.high: 1,
    Severity.medium: 2,
    Severity.low: 3,
    Severity.info: 4,
}


@dataclass(slots=True)
class FindingDraft:
    dimension: Dimension
    severity: Severity
    title: str
    file_path: str
    line_start: int
    line_end: int | None
    evidence: str
    root_cause: str
    impact: str
    remediation: str
    confidence: float = 0.5
    evidence_verified: bool = False
    rule_id: str | None = None


@dataclass(slots=True)
class AgentReviewResult:
    """Outcome of one LLM agent review, before persistence."""

    drafts: list[FindingDraft]
    summary: str
    reported: int
    rejected: int
    corrections: int
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float


def finding_fingerprint(draft: FindingDraft) -> str:
    material = "|".join(
        [
            draft.dimension.value,
            draft.rule_id or "",
            draft.file_path,
            str(draft.line_start),
            draft.title.strip().lower(),
        ]
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def severity_counts(items: Iterable[Finding | FindingDraft]) -> dict[str, int]:
    counts = {severity.value: 0 for severity in Severity}
    for item in items:
        counts[item.severity.value] += 1
    return counts


def safe_relative_path(path: str) -> str | None:
    candidate = path.replace("\\", "/").lstrip("/")
    parts = PurePosixPath(candidate).parts
    if not parts or ".." in parts:
        return None
    return candidate
