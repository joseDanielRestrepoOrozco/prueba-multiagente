import time
from dataclasses import dataclass
from typing import Protocol

from sqlmodel import Session

from audit_agent.config import settings
from audit_agent.events import add_event
from audit_agent.models import AuditRun, RunStatus, utcnow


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


def build_pipeline() -> AuditPipeline:
    """Return the pipeline implementation for the worker.

    The real multi-agent pipeline will replace the stub in the next slice.
    """

    return StubPipeline()
