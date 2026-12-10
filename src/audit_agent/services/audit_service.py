import logging

from audit_agent.domain.entities import AuditRun
from audit_agent.domain.enums import RunStatus
from audit_agent.domain.findings import severity_counts
from audit_agent.domain.outcomes import RunOutcome
from audit_agent.domain.snapshots import Snapshot
from audit_agent.domain.time import utcnow
from audit_agent.services.finding_service import FindingService
from audit_agent.services.ports import (
    InventoryBuilder,
    SecretScanner,
    SnapshotFetcher,
    TextReaderFactory,
)
from audit_agent.services.run_service import RunService

logger = logging.getLogger("audit_agent.audit_service")


class AuditService:
    """Orchestrates the audit stages for one run.

    The quality and testing dimensions still need their own agents. The
    deterministic secret scan is the security baseline the LLM agent will
    extend, not replace.
    """

    def __init__(
        self,
        *,
        runs: RunService,
        findings: FindingService,
        fetcher: SnapshotFetcher,
        inventory_builder: InventoryBuilder,
        reader_factory: TextReaderFactory,
        scanner: SecretScanner,
        max_findings: int,
    ) -> None:
        self.runs = runs
        self.findings = findings
        self.fetcher = fetcher
        self.inventory_builder = inventory_builder
        self.reader_factory = reader_factory
        self.scanner = scanner
        self.max_findings = max_findings

    def execute(self, run: AuditRun) -> RunOutcome:
        snapshot: Snapshot | None = None
        try:
            if run.started_at is None:
                run.started_at = utcnow()
            self.runs.record_stage(
                run,
                "fetch_snapshot",
                f"Downloading {run.repo_full_name}@{run.commit_sha[:7]}",
            )
            snapshot = self.fetcher.fetch(run.repo_full_name, run.commit_sha)
            reader = self.reader_factory.for_root(snapshot.root)
            inventory = self.inventory_builder.build(snapshot.root)

            self.runs.record_stage(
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

            drafts = self.scanner.scan(
                inventory,
                reader,
                limit=self.max_findings,
            )
            self.runs.record_stage(
                run,
                "analyze_security",
                f"Secret scan found {len(drafts)} candidate(s)",
                data={"candidates": len(drafts)},
            )

            saved = self.findings.save_validated(run.id, drafts, reader)
            findings = self.findings.list_by_run(run.id)
            counts = severity_counts(findings)

            self.runs.record_stage(
                run,
                "validate",
                f"Persisted {len(saved)} new finding(s); {len(findings)} total",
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

            self.runs.record_stage(run, "summarize", summary)

            outcome = RunOutcome(
                status=RunStatus.completed,
                summary=summary,
                findings_count=len(findings),
            )
            self.runs.complete(run, outcome)
            return outcome
        except Exception as exc:  # noqa: BLE001 - one run must not kill the worker
            logger.exception("Run %s failed", run.id)
            self.runs.fail_attempt(run, f"{type(exc).__name__}: {exc}")
            return RunOutcome(status=run.status, summary="")
        finally:
            if snapshot is not None:
                snapshot.close()
