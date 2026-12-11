"""Translate validated agent output into domain finding drafts."""

from audit_agent.agents.mapping import normalize_rule_id
from audit_agent.agents.security.schema import AgentFinding, SecurityReview
from audit_agent.domain.enums import Dimension, Severity
from audit_agent.domain.findings import FindingDraft

__all__ = ["finding_to_draft", "normalize_rule_id", "review_to_drafts"]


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
