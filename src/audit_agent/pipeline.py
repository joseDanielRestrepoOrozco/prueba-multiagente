import time
from dataclasses import dataclass
from typing import Protocol

from sqlmodel import Session, select

from audit_agent.config import settings
from audit_agent.events import add_event
from audit_agent.findings import save_findings, severity_counts
from audit_agent.inventory import build_inventory
from audit_agent.models import AuditRun, Finding, RunStatus, utcnow
from audit_agent.scanners.secrets import scan_secrets
from audit_agent.snapshot import SnapshotFetcher, build_fetcher


@dataclass(slots=True)
class RunOutcome:
    status: RunStatus
    summary: str
    findings_count: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0


class AuditPipeline(Protocol):
    def execute(self, run: AuditRun, session: Session) -> RunOutcome: ...


class StubPipeline:
    """Placeholder pipeline used to validate the worker state machine.

    It walks the stages the real pipeline will have, records an event for each
    one, and completes without calling any LLM.
    """

    stages = (
        ("fetch_snapshot", "Snapshot fetched"),
        ("recon", "Repository inventory built"),
        ("analyze_security", "Security analysis finished"),
        ("analyze_quality", "Quality analysis finished"),
        ("analyze_testing", "Testing analysis finished"),
        ("validate", "Findings validated"),
        ("summarize", "Summary generated"),
    )

    def __init__(self, delay_seconds: float | None = None) -> None:
        self.delay_seconds = (
            settings.stub_stage_delay_seconds if delay_seconds is None else delay_seconds
        )

    def execute(self, run: AuditRun, session: Session) -> RunOutcome:
        for stage, message in self.stages:
            run.heartbeat_at = utcnow()
            session.add(run)
            add_event(session, run.id, stage, message)
            session.commit()
            if self.delay_seconds:
                time.sleep(self.delay_seconds)

        return RunOutcome(
            status=RunStatus.completed,
            summary=f"Stub audit completed for {run.repo_full_name}@{run.commit_sha[:7]}.",
        )


class SecurityScanPipeline:
    """First real pipeline slice: fetch a snapshot and scan for secrets.

    The quality and testing dimensions still need their own agents. The
    deterministic secret scan is the security baseline the LLM agent will
    extend, not replace.
    """

    def __init__(self, fetcher: SnapshotFetcher | None = None) -> None:
        self.fetcher = fetcher or build_fetcher()

    def _stage(
        self,
        session: Session,
        run: AuditRun,
        stage: str,
        message: str,
        data: dict | None = None,
    ) -> None:
        run.heartbeat_at = utcnow()
        session.add(run)
        add_event(session, run.id, stage, message, data=data)
        session.commit()

    def execute(self, run: AuditRun, session: Session) -> RunOutcome:
        snapshot = None
        try:
            self._stage(
                session,
                run,
                "fetch_snapshot",
                f"Downloading {run.repo_full_name}@{run.commit_sha[:7]}",
            )
            snapshot = self.fetcher.fetch(run.repo_full_name, run.commit_sha)

            inventory = build_inventory(snapshot.root)
            self._stage(
                session,
                run,
                "recon",
                f"Indexed {len(inventory.files)} files",
                data={
                    "files_scanned": len(inventory.files),
                    "total_files_seen": inventory.total_files_seen,
                    "skipped_binary": inventory.skipped_binary,
                    "skipped_large": inventory.skipped_large,
                    "truncated": inventory.truncated,
                },
            )

            drafts = scan_secrets(
                inventory,
                limit=settings.max_findings_per_scan,
            )
            self._stage(
                session,
                run,
                "analyze_security",
                f"Secret scan found {len(drafts)} candidate(s)",
                data={"candidates": len(drafts)},
            )

            saved = save_findings(session, run, drafts, inventory)
            findings = session.exec(select(Finding).where(Finding.run_id == run.id)).all()
            counts = severity_counts(findings)

            self._stage(
                session,
                run,
                "validate",
                f"Persisted {saved} new finding(s); {len(findings)} total",
            )

            if findings:
                summary = (
                    f"Security scan completed: {len(inventory.files)} files scanned, "
                    f"{len(findings)} finding(s) "
                    f"(critical: {counts['critical']}, high: {counts['high']}, "
                    f"medium: {counts['medium']})."
                )
            else:
                summary = (
                    f"Security scan completed: {len(inventory.files)} files scanned, "
                    "no secrets detected."
                )

            self._stage(session, run, "summarize", summary)
            return RunOutcome(
                status=RunStatus.completed,
                summary=summary,
                findings_count=len(findings),
            )
        finally:
            if snapshot is not None:
                snapshot.cleanup()


def build_pipeline() -> AuditPipeline:
    """Return the pipeline implementation for the worker."""

    return SecurityScanPipeline()
