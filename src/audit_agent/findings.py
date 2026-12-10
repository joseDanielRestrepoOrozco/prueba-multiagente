import hashlib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import PurePosixPath

from sqlmodel import Session, select

from audit_agent.inventory import Inventory
from audit_agent.models import (
    AuditRun,
    Dimension,
    Finding,
    Severity,
)
from audit_agent.redaction import redact_secrets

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


def _safe_relative_path(path: str) -> str | None:
    candidate = path.replace("\\", "/").lstrip("/")
    parts = PurePosixPath(candidate).parts
    if not parts or ".." in parts:
        return None
    return candidate


def save_findings(
    session: Session,
    run: AuditRun,
    drafts: Iterable[FindingDraft],
    inventory: Inventory,
) -> int:
    """Validate findings against the snapshot and persist the unique ones."""

    existing_fingerprints = set(
        session.exec(select(Finding.fingerprint).where(Finding.run_id == run.id)).all()
    )
    saved = 0

    for draft in drafts:
        relative_path = _safe_relative_path(draft.file_path)
        if relative_path is None:
            continue

        text = inventory.read_text(relative_path)
        if text is None:
            continue

        line_count = text.count("\n") + 1
        if draft.line_start < 1 or draft.line_start > line_count:
            continue

        if not draft.evidence_verified:
            snippet = draft.evidence.strip()
            if snippet and snippet not in text:
                continue

        fingerprint = finding_fingerprint(draft)
        if fingerprint in existing_fingerprints:
            continue
        existing_fingerprints.add(fingerprint)

        session.add(
            Finding(
                run_id=run.id,
                dimension=draft.dimension,
                severity=draft.severity,
                rule_id=draft.rule_id,
                title=draft.title,
                file_path=relative_path,
                line_start=draft.line_start,
                line_end=draft.line_end or draft.line_start,
                evidence=redact_secrets(draft.evidence)[:500],
                root_cause=draft.root_cause,
                impact=draft.impact,
                remediation=draft.remediation,
                confidence=max(0.0, min(1.0, draft.confidence)),
                evidence_verified=draft.evidence_verified,
                fingerprint=fingerprint,
            )
        )
        saved += 1

    if saved:
        run.findings_count += saved
        session.add(run)
        session.commit()

    return saved
