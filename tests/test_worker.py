from datetime import timedelta

from sqlmodel import Session, select

from audit_agent.models import AuditRun, RunEvent, RunStatus, utcnow
from audit_agent.pipeline import StubPipeline
from audit_agent.worker import claim_next_run, execute_run, requeue_stale_runs


def _new_run(
    *,
    sha: str,
    status: RunStatus = RunStatus.queued,
    attempts: int = 0,
    max_attempts: int = 3,
    heartbeat_at=None,
) -> AuditRun:
    return AuditRun(
        repo_full_name="acme/demo",
        commit_sha=sha,
        status=status,
        attempts=attempts,
        max_attempts=max_attempts,
        heartbeat_at=heartbeat_at,
    )


def test_worker_claims_and_completes(session: Session) -> None:
    run = _new_run(sha="d" * 40)
    session.add(run)
    session.commit()
    session.refresh(run)

    claimed = claim_next_run(session, "test-worker")
    assert claimed is not None
    assert claimed.status == RunStatus.running
    assert claimed.attempts == 1
    assert claimed.worker_id == "test-worker"

    outcome = execute_run(session, claimed, StubPipeline(delay_seconds=0))
    session.refresh(claimed)

    assert outcome.status == RunStatus.completed
    assert claimed.status == RunStatus.completed
    assert claimed.finished_at is not None
    assert claimed.findings_count == 0

    events = session.exec(select(RunEvent).where(RunEvent.run_id == run.id)).all()
    stages = {event.stage for event in events}
    assert "claimed" in stages
    assert "analyze_security" in stages
    assert "finished" in stages


def test_claim_returns_none_when_queue_is_empty(session: Session) -> None:
    assert claim_next_run(session, "test-worker") is None


def test_stale_run_is_requeued(session: Session) -> None:
    run = _new_run(
        sha="e" * 40,
        status=RunStatus.running,
        attempts=1,
        heartbeat_at=utcnow() - timedelta(seconds=999),
    )
    session.add(run)
    session.commit()

    requeued = requeue_stale_runs(session, stale_after_seconds=60)
    session.refresh(run)

    assert requeued == 1
    assert run.status == RunStatus.queued
    assert run.attempts == 1
    assert run.last_error == "Worker heartbeat expired; run requeued"


def test_stale_run_fails_after_retry_budget(session: Session) -> None:
    run = _new_run(
        sha="f" * 40,
        status=RunStatus.running,
        attempts=3,
        max_attempts=3,
        heartbeat_at=utcnow() - timedelta(seconds=999),
    )
    session.add(run)
    session.commit()

    requeued = requeue_stale_runs(session, stale_after_seconds=60)
    session.refresh(run)

    assert requeued == 1
    assert run.status == RunStatus.failed
    assert run.finished_at is not None


class ExplodingPipeline:
    def execute(self, run, session):  # noqa: ANN001
        raise RuntimeError("boom")


def test_failed_attempt_is_requeued(session: Session) -> None:
    run = _new_run(sha="1" * 40, attempts=1, max_attempts=3)
    session.add(run)
    session.commit()
    session.refresh(run)

    outcome = execute_run(session, run, ExplodingPipeline())
    session.refresh(run)

    assert outcome.status == RunStatus.queued
    assert run.status == RunStatus.queued
    assert run.last_error is not None
    assert "boom" in run.last_error


def test_failed_attempt_stops_at_max_attempts(session: Session) -> None:
    run = _new_run(sha="2" * 40, attempts=3, max_attempts=3)
    session.add(run)
    session.commit()
    session.refresh(run)

    outcome = execute_run(session, run, ExplodingPipeline())
    session.refresh(run)

    assert outcome.status == RunStatus.failed
    assert run.status == RunStatus.failed
    assert run.finished_at is not None
