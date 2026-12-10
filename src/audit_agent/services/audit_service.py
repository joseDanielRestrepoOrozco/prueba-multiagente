import logging

from audit_agent.domain.entities import AuditRun, Finding
from audit_agent.domain.enums import RunStatus
from audit_agent.domain.findings import AgentReviewResult, severity_counts
from audit_agent.domain.outcomes import RunOutcome
from audit_agent.domain.snapshots import Inventory, Snapshot, TextReader
from audit_agent.domain.time import utcnow
from audit_agent.services.finding_service import FindingService
from audit_agent.services.ports import (
    InventoryBuilder,
    SecretScanner,
    SecurityReviewer,
    SnapshotFetcher,
    TextReaderFactory,
)
from audit_agent.services.run_service import RunService

logger = logging.getLogger("audit_agent.audit_service")

AGENT_STAGE = "analyze_security_agent"


class AuditService:
    """Orchestrates the audit stages for one run.

    The deterministic secret scan is the security baseline. The LLM security
    agent extends it: its findings are validated against the same snapshot and
    its usage is charged to the run. A failing agent never discards the
    baseline: the run finishes as `partial` with the deterministic results.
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
    ) -> None:
        self.runs = runs
        self.findings = findings
        self.fetcher = fetcher
        self.inventory_builder = inventory_builder
        self.reader_factory = reader_factory
        self.scanner = scanner
        self.max_findings = max_findings
        self.security_agent = security_agent

    def execute(self, run: AuditRun) -> RunOutcome:
        snapshot: Snapshot | None = None
        agent_result: AgentReviewResult | None = None
        agent_failed = False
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
            deterministic_saved = self.findings.save_validated(run.id, drafts, reader)
            findings = self.findings.list_by_run(run.id)
            self.runs.record_stage(
                run,
                "validate",
                f"Persisted {len(deterministic_saved)} new finding(s); "
                f"{len(findings)} total",
            )

            agent_result, agent_failed = self._run_security_agent(
                run,
                inventory,
                reader,
            )

            findings = self.findings.list_by_run(run.id)
            counts = severity_counts(findings)

            summary = self._summarize(
                inventory,
                findings,
                counts,
                agent_result,
                agent_failed,
            )
            self.runs.record_stage(run, "summarize", summary)

            outcome = RunOutcome(
                status=RunStatus.partial if agent_failed else RunStatus.completed,
                summary=summary,
                findings_count=len(findings),
                prompt_tokens=agent_result.prompt_tokens if agent_result else 0,
                completion_tokens=(agent_result.completion_tokens if agent_result else 0),
                cost_usd=agent_result.cost_usd if agent_result else 0.0,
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

    def _run_security_agent(
        self,
        run: AuditRun,
        inventory: Inventory,
        reader: TextReader,
    ) -> tuple[AgentReviewResult | None, bool]:
        if self.security_agent is None:
            self.runs.record_stage(
                run,
                AGENT_STAGE,
                "Security agent skipped: no LLM API key configured",
            )
            return None, False

        try:
            result = self.security_agent.review(run, inventory, reader)
        except Exception as exc:  # noqa: BLE001 - keep the deterministic baseline
            logger.exception("Security agent failed for run %s", run.id)
            self.runs.record_stage(
                run,
                AGENT_STAGE,
                f"Security agent failed: {type(exc).__name__}: {exc}",
                level="error",
            )
            return None, True

        saved = self.findings.save_validated(run.id, result.drafts, reader)
        self.runs.record_stage(
            run,
            AGENT_STAGE,
            (
                f"Security agent reported {result.reported} finding(s): "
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
        agent_result: AgentReviewResult | None,
        agent_failed: bool,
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

        if agent_failed:
            summary += " Security agent failed; deterministic results were preserved."
        elif agent_result is not None:
            summary += (
                f" Agent: {agent_result.reported} reported, "
                f"{len(agent_result.drafts)} verified, "
                f"{agent_result.rejected} rejected."
            )

        return summary
