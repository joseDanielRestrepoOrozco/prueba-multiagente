from collections.abc import Iterable

from audit_agent.domain.entities import Finding
from audit_agent.domain.enums import Dimension, Severity
from audit_agent.domain.errors import FindingNotFoundError
from audit_agent.domain.findings import (
    SEVERITY_RANK,
    FindingDraft,
    finding_fingerprint,
    safe_relative_path,
)
from audit_agent.domain.snapshots import TextReader
from audit_agent.services.ports import FindingRepository, SecretRedactor


class FindingService:
    def __init__(
        self,
        findings: FindingRepository,
        redactor: SecretRedactor,
    ) -> None:
        self.findings = findings
        self.redactor = redactor

    def list_by_run(
        self,
        run_id: str,
        severity: Severity | None = None,
        dimension: Dimension | None = None,
    ) -> list[Finding]:
        findings = self.findings.list_by_run(run_id, severity, dimension)
        findings.sort(
            key=lambda finding: (
                SEVERITY_RANK[finding.severity],
                finding.file_path,
                finding.line_start,
            )
        )
        return findings

    def get(self, finding_id: str) -> Finding:
        finding = self.findings.get(finding_id)
        if finding is None:
            raise FindingNotFoundError(finding_id)
        return finding

    def save_validated(
        self,
        run_id: str,
        drafts: Iterable[FindingDraft],
        reader: TextReader,
    ) -> list[Finding]:
        """Validate drafts against the snapshot and persist the unique ones."""

        existing_fingerprints = self.findings.fingerprints_for_run(run_id)
        to_save: list[Finding] = []

        for draft in drafts:
            relative_path = safe_relative_path(draft.file_path)
            if relative_path is None:
                continue

            text = reader.read_text(relative_path)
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

            to_save.append(
                Finding.new(
                    run_id=run_id,
                    dimension=draft.dimension,
                    severity=draft.severity,
                    rule_id=draft.rule_id,
                    title=draft.title,
                    file_path=relative_path,
                    line_start=draft.line_start,
                    line_end=draft.line_end or draft.line_start,
                    evidence=self.redactor.redact(draft.evidence)[:500],
                    root_cause=draft.root_cause,
                    impact=draft.impact,
                    remediation=draft.remediation,
                    confidence=max(0.0, min(1.0, draft.confidence)),
                    evidence_verified=draft.evidence_verified,
                    fingerprint=fingerprint,
                )
            )

        if to_save:
            self.findings.save_many(to_save)

        return to_save
