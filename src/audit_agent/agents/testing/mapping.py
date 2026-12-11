"""Translate validated testing agent output into domain finding drafts."""

from audit_agent.agents.mapping import normalize_rule_id
from audit_agent.agents.testing.schema import TestingFinding, TestingReview
from audit_agent.domain.enums import Dimension, Severity
from audit_agent.domain.findings import FindingDraft


def finding_to_draft(finding: TestingFinding) -> FindingDraft:
    return FindingDraft(
        dimension=Dimension.testing,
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


def review_to_drafts(review: TestingReview) -> list[FindingDraft]:
    return [finding_to_draft(finding) for finding in review.findings]
