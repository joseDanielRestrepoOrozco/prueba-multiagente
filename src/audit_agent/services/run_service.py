from collections.abc import Callable, Sequence
from datetime import timedelta

from audit_agent.domain.entities import AuditRun, RunEvent
from audit_agent.domain.enums import RunStatus
from audit_agent.domain.errors import DuplicateRunError, RunNotFoundError
from audit_agent.domain.outcomes import RunOutcome
from audit_agent.domain.time import utcnow
from audit_agent.services.ports import EventRepository, RunRepository, RunScopeRepository


class RunService:
    """Use cases around the audit run lifecycle and its queue."""

    def __init__(
        self,
        runs: RunRepository,
        events: EventRepository,
        *,
        default_max_attempts: int,
        scopes: RunScopeRepository | None = None,
    ) -> None:
        self.runs = runs
        self.events = events
        self.default_max_attempts = default_max_attempts
        self.scopes = scopes

    def create_or_get(
        self,
        repo_full_name: str,
        commit_sha: str,
        ref: str,
        paths: Sequence[str] = (),
    ) -> tuple[AuditRun, bool]:
        commit_sha = commit_sha.lower()
        existing = self.runs.get_by_repo_and_sha(repo_full_name, commit_sha)
        if existing is not None:
            return existing, False

        run = AuditRun.new(
            repo_full_name=repo_full_name,
            commit_sha=commit_sha,
            ref=ref,
            max_attempts=self.default_max_attempts,
        )
        try:
            created = self.runs.create(run)
        except DuplicateRunError:
            # Two identical requests raced. Return the winner.
            existing = self.runs.get_by_repo_and_sha(repo_full_name, commit_sha)
            if existing is None:
                raise
            return existing, False

        if self.scopes is not None and paths:
            self.scopes.replace(created.id, tuple(paths))

        self.events.add(
            RunEvent(
                run_id=created.id,
                stage="queued",
                message="Run accepted and queued",
            )
        )
        return created, True

    def get_scope(self, run_id: str) -> tuple[str, ...]:
        if self.scopes is None:
            return ()
        return self.scopes.get(run_id)

    def get(self, run_id: str) -> AuditRun:
        run = self.runs.get(run_id)
        if run is None:
            raise RunNotFoundError(run_id)
        return run

    def list_recent(self, limit: int) -> list[AuditRun]:
        return self.runs.list_recent(limit)

    def list_events(self, run_id: str, limit: int) -> list[RunEvent]:
        self.get(run_id)
        return self.events.list_by_run(run_id, limit)

    def claim_next(self, worker_id: str) -> AuditRun | None:
        run = self.runs.claim_next(worker_id)
        if run is None:
            return None

        self.events.add(
            RunEvent(
                run_id=run.id,
                stage="claimed",
                message=f"Claimed by worker {worker_id}",
                data={"attempt": run.attempts},
            )
        )
        return run

    def record_stage(
        self,
        run: AuditRun,
        stage: str,
        message: str,
        data: dict | None = None,
        level: str = "info",
    ) -> None:
        run.heartbeat_at = utcnow()
        self.runs.save(run)
        self.events.add(
            RunEvent(
                run_id=run.id,
                stage=stage,
                message=message,
                level=level,
                data=data,
            )
        )

    def requeue_stale(
        self,
        stale_after_seconds: int,
        on_failed: Callable[[AuditRun], None] | None = None,
    ) -> int:
        cutoff = utcnow() - timedelta(seconds=stale_after_seconds)
        stale_runs = self.runs.list_stale(cutoff)

        for run in stale_runs:
            if run.attempts >= run.max_attempts:
                run.status = RunStatus.failed
                run.finished_at = utcnow()
                run.last_error = "Worker heartbeat expired and retry budget exhausted"
                self.runs.save(run)
                self.events.add(
                    RunEvent(
                        run_id=run.id,
                        stage="reaper",
                        message="Run failed after stale heartbeat",
                        level="error",
                        data={"attempts": run.attempts},
                    )
                )
                if on_failed is not None:
                    on_failed(run)
            else:
                run.status = RunStatus.queued
                run.worker_id = None
                run.locked_at = None
                run.heartbeat_at = None
                run.last_error = "Worker heartbeat expired; run requeued"
                self.runs.save(run)
                self.events.add(
                    RunEvent(
                        run_id=run.id,
                        stage="reaper",
                        message="Stale run requeued",
                        level="warning",
                        data={"attempts": run.attempts},
                    )
                )

        return len(stale_runs)

    def complete(self, run: AuditRun, outcome: RunOutcome) -> AuditRun:
        run.status = outcome.status
        run.summary = outcome.summary
        run.findings_count = outcome.findings_count
        run.prompt_tokens += outcome.prompt_tokens
        run.completion_tokens += outcome.completion_tokens
        run.cost_usd += outcome.cost_usd
        run.finished_at = utcnow()
        run.heartbeat_at = utcnow()
        run.last_error = None

        saved = self.runs.save(run)
        self.events.add(
            RunEvent(
                run_id=saved.id,
                stage="finished",
                message=f"Run finished with status {outcome.status.value}",
                data={"findings_count": outcome.findings_count},
            )
        )
        return saved

    def fail_attempt(self, run: AuditRun, error: str) -> AuditRun:
        run.last_error = error

        if run.attempts < run.max_attempts:
            run.status = RunStatus.queued
            run.worker_id = None
            run.locked_at = None
            run.heartbeat_at = None
            message = f"Attempt failed; run requeued: {error}"
        else:
            run.status = RunStatus.failed
            run.finished_at = utcnow()
            message = f"Run failed: {error}"

        saved = self.runs.save(run)
        self.events.add(
            RunEvent(
                run_id=saved.id,
                stage="failed",
                message=message,
                level="error",
                data={"attempt": run.attempts},
            )
        )
        return saved
