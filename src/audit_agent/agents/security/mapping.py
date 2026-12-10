"""Translate validated agent output into domain finding drafts."""

import re

from audit_agent.agents.security.schema import AgentFinding, SecurityReview
from audit_agent.domain.enums import Dimension, Severity
from audit_agent.domain.findings import FindingDraft

RULE_ID_MAX_LENGTH = 64
SLUG_SEPARATORS = re.compile(r"[^a-z0-9]+")


def normalize_rule_id(value: str | None) -> str | None:
    if not value:
        return None
    slug = SLUG_SEPARATORS.sub("-", value.strip().lower()).strip("-")
    if not slug:
        return None
    return slug[:RULE_ID_MAX_LENGTH]


def finding_to_draft(finding: AgentFinding) -> FindingDraft:
    return FindingDraft(
        dimension=Dimension.security,
        severity=Severity(finding.severity),
        rule_id=normalize_rule_id(finding.rule_id),
        title=finding.title.strip(),
        file_path=finding.file_path,
        line_start=finding.line_start,
        line_end=finding.line_end or finding.line_start,
        evidence=finding.evidence,
        root_cause=finding.root_cause,
        impact=finding.impact,
        remediation=finding.remediation,
        confidence=finding.confidence,
        evidence_verified=True,
    )


def review_to_drafts(review: SecurityReview) -> list[FindingDraft]:
    return [finding_to_draft(finding) for finding in review.findings]
