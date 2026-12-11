import logging

from audit_agent.domain.entities import AuditRun, Finding
from audit_agent.domain.enums import RunStatus
from audit_agent.domain.findings import AgentReviewResult, severity_counts
from audit_agent.domain.notifications import build_completion_message
from audit_agent.domain.outcomes import RunOutcome
from audit_agent.domain.snapshots import Inventory, Snapshot, TextReader
from audit_agent.domain.time import utcnow
from audit_agent.services.finding_service import FindingService
from audit_agent.services.ports import (
    InventoryBuilder,
    Notifier,
    QualityReviewer,
    SecretScanner,
    SecurityReviewer,
    SnapshotFetcher,
    TestingReviewer,
    TextReaderFactory,
)
from audit_agent.services.run_service import RunService

logger = logging.getLogger("audit_agent.audit_service")

SECURITY_AGENT_STAGE = "analyze_security_agent"
QUALITY_AGENT_STAGE = "analyze_quality_agent"
TESTING_AGENT_STAGE = "analyze_testing_agent"


class AuditService:
    """Orchestrates the audit stages for one run.

    The deterministic secret scan is the security baseline. The LLM agents
    extend it: their findings are validated against the same snapshot and their
    usage is charged to the run. A failing agent never discards the baseline or
    the other agent: the run finishes as `partial` with what succeeded.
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
        security_agent: SecurityReviewer | None = None,
        quality_agent: QualityReviewer | None = None,
        testing_agent: TestingReviewer | None = None,
        notifier: Notifier | None = None,
    ) -> None:
        self.runs = runs
        self.findings = findings
        self.fetcher = fetcher
        self.inventory_builder = inventory_builder
        self.reader_factory = reader_factory
        self.scanner = scanner
        self.max_findings = max_findings
        self.security_agent = security_agent
        self.quality_agent = quality_agent
        self.testing_agent = testing_agent
        self.notifier = notifier

    def execute(self, run: AuditRun) -> RunOutcome:
        snapshot: Snapshot | None = None
        security_result: AgentReviewResult | None = None
        quality_result: AgentReviewResult | None = None
        testing_result: AgentReviewResult | None = None
        security_failed = False
        quality_failed = False
        testing_failed = False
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
            scope_paths = self.runs.get_scope(run.id)
            inventory = self.inventory_builder.build(
                snapshot.root,
                allowed_paths=set(scope_paths) if scope_paths else None,
            )
            recon_data = {
                "files_scanned": len(inventory.files),
                "total_files_seen": inventory.total_files_seen,
                "skipped_binary": inventory.skipped_binary,
                "skipped_large": inventory.skipped_large,
                "truncated": inventory.truncated,
            }
            recon_message = f"Indexed {len(inventory.files)} files"
            if scope_paths:
                indexed = {snapshot_file.path for snapshot_file in inventory.files}
                recon_data["scope_paths"] = len(scope_paths)
                recon_data["scope_missing"] = len(set(scope_paths) - indexed)
                recon_message = (
                    f"Indexed {len(inventory.files)} changed file(s) "
                    f"of {len(scope_paths)} scoped path(s)"
                )

            self.runs.record_stage(
                run,
                "recon",
                recon_message,
                data=recon_data,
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
            deterministic_saved = self.findings.save_validated(run.id, drafts, reader)
            findings = self.findings.list_by_run(run.id)
            self.runs.record_stage(
                run,
                "validate",
                f"Persisted {len(deterministic_saved)} new finding(s); "
                f"{len(findings)} total",
            )

            security_result, security_failed = self._run_reviewer(
                run,
                inventory,
                reader,
                reviewer=self.security_agent,
                label="Security agent",
                stage=SECURITY_AGENT_STAGE,
            )
            quality_result, quality_failed = self._run_reviewer(
                run,
                inventory,
                reader,
                reviewer=self.quality_agent,
                label="Quality agent",
                stage=QUALITY_AGENT_STAGE,
                announce_skip=False,
            )
            testing_result, testing_failed = self._run_reviewer(
                run,
                inventory,
                reader,
                reviewer=self.testing_agent,
                label="Testing agent",
                stage=TESTING_AGENT_STAGE,
                announce_skip=False,
            )

            findings = self.findings.list_by_run(run.id)
            counts = severity_counts(findings)
            failed = security_failed or quality_failed or testing_failed
            failed_labels = []
            if security_failed:
                failed_labels.append("Security agent")
            if quality_failed:
                failed_labels.append("Quality agent")
            if testing_failed:
                failed_labels.append("Testing agent")

            summary = self._summarize(
                inventory,
                findings,
                counts,
                security_result,
                quality_result,
                testing_result,
                failed_labels,
                scope_paths=len(scope_paths),
            )
            self.runs.record_stage(run, "summarize", summary)

            results = [
                result
                for result in (security_result, quality_result, testing_result)
                if result is not None
            ]
            outcome = RunOutcome(
                status=RunStatus.partial if failed else RunStatus.completed,
                summary=summary,
                findings_count=len(findings),
                prompt_tokens=sum(result.prompt_tokens for result in results),
                completion_tokens=sum(result.completion_tokens for result in results),
                cost_usd=sum((result.cost_usd for result in results), 0.0),
            )
            self.runs.complete(run, outcome)
            self._notify(run, findings, outcome)
            return outcome
        except Exception as exc:  # noqa: BLE001 - one run must not kill the worker
            logger.exception("Run %s failed", run.id)
            saved = self.runs.fail_attempt(run, f"{type(exc).__name__}: {exc}")
            if saved.status == RunStatus.failed:
                self.notify_failed(saved)
            return RunOutcome(status=run.status, summary="")
        finally:
            if snapshot is not None:
                snapshot.close()

    def _run_reviewer(
        self,
        run: AuditRun,
        inventory: Inventory,
        reader: TextReader,
        *,
        reviewer: SecurityReviewer | QualityReviewer | None,
        label: str,
        stage: str,
        announce_skip: bool = True,
    ) -> tuple[AgentReviewResult | None, bool]:
        if reviewer is None:
            # The security stage keeps its skip event for baseline compatibility;
            # quality stays silent when disabled so an agent-less run keeps the
            # same event list it had before the second dimension existed.
            if announce_skip:
                self.runs.record_stage(
                    run,
                    stage,
                    f"{label} skipped: no LLM API key configured",
                )
            return None, False

        try:
            result = reviewer.review(run, inventory, reader)
        except Exception as exc:  # noqa: BLE001 - keep the rest of the audit
            logger.exception("%s failed for run %s", label, run.id)
            self.runs.record_stage(
                run,
                stage,
                f"{label} failed: {type(exc).__name__}: {exc}",
                level="error",
            )
            return None, True

        saved = self.findings.save_validated(run.id, result.drafts, reader)
        self.runs.record_stage(
            run,
            stage,
            (
                f"{label} reported {result.reported} finding(s): "
                f"{len(result.drafts)} verified, {result.rejected} rejected, "
                f"{result.corrections} correction round(s)"
            ),
            data={
                "reported": result.reported,
                "verified": len(result.drafts),
                "saved": len(saved),
                "rejected": result.rejected,
                "corrections": result.corrections,
                "prompt_tokens": result.prompt_tokens,
                "completion_tokens": result.completion_tokens,
                "cost_usd": result.cost_usd,
            },
        )
        return result, False

    def _summarize(
        self,
        inventory: Inventory,
        findings: list[Finding],
        counts: dict[str, int],
        security_result: AgentReviewResult | None,
        quality_result: AgentReviewResult | None,
        testing_result: AgentReviewResult | None,
        failed_labels: list[str],
        scope_paths: int = 0,
    ) -> str:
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

        if security_result is not None:
            summary += (
                f" Agent: {security_result.reported} reported, "
                f"{len(security_result.drafts)} verified, "
                f"{security_result.rejected} rejected."
            )
        if quality_result is not None:
            summary += (
                f" Quality agent: {quality_result.reported} reported, "
                f"{len(quality_result.drafts)} verified, "
                f"{quality_result.rejected} rejected."
            )
        if testing_result is not None:
            summary += (
                f" Testing agent: {testing_result.reported} reported, "
                f"{len(testing_result.drafts)} verified, "
                f"{testing_result.rejected} rejected."
            )

        if failed_labels == ["Security agent"]:
            summary += " Security agent failed; deterministic results were preserved."
        elif len(failed_labels) == 1:
            summary += (
                f" {failed_labels[0]} failed; the remaining results were preserved."
            )
        elif failed_labels:
            joined = ", ".join(failed_labels[:-1]) + f" and {failed_labels[-1]}"
            summary += f" {joined} failed; the remaining results were preserved."

        if scope_paths:
            summary += f" Scoped to {scope_paths} changed path(s)."

        return summary

    def notify_failed(self, run: AuditRun) -> None:
        """Send the completion notification for a run that finished failed."""

        findings = self.findings.list_by_run(run.id)
        outcome = RunOutcome(
            status=RunStatus.failed,
            summary=f"Run failed after {run.attempts} attempt(s).",
            findings_count=len(findings),
        )
        self._notify(run, findings, outcome)

    def _notify(self, run: AuditRun, findings: list[Finding], outcome: RunOutcome) -> None:
        if self.notifier is None:
            return
        try:
            message = build_completion_message(run, findings, outcome)
            self.notifier.send(self.findings.redactor.redact(message))
            self.runs.record_stage(run, "notify", "Completion notification sent")
        except Exception as exc:  # noqa: BLE001 - notification must never fail the run
            # Never log the exception text: the Telegram adapter URL contains the
            # bot token, so only a status or the exception type is recorded.
            status_code = getattr(getattr(exc, "response", None), "status_code", None)
            detail = f"HTTP {status_code}" if status_code is not None else type(exc).__name__
            logger.warning("Notification failed for run %s (%s)", run.id, detail)
            try:
                self.runs.record_stage(
                    run,
                    "notify",
                    f"Notification failed: {detail}",
                    level="error",
                )
            except Exception:  # noqa: BLE001 - the run already finished
                logger.exception("Could not record notification failure for run %s", run.id)
