from datetime import timedelta

from sqlmodel import Session

from audit_agent.domain.entities import AuditRun
from audit_agent.domain.enums import RunStatus
from audit_agent.domain.outcomes import RunOutcome
from audit_agent.domain.time import utcnow
from audit_agent.infrastructure.repositories.events import SqlEventRepository
from audit_agent.infrastructure.repositories.runs import SqlRunRepository
from audit_agent.services.run_service import RunService


def _repo(session: Session) -> SqlRunRepository:
    return SqlRunRepository(session)


def _service(session: Session) -> RunService:
    return RunService(
        SqlRunRepository(session),
        SqlEventRepository(session),
        default_max_attempts=3,
    )


def _new_run(
    *,
    sha: str,
    status: RunStatus = RunStatus.queued,
    attempts: int = 0,
    max_attempts: int = 3,
    heartbeat_at=None,
) -> AuditRun:
    run = AuditRun.new(
        "acme/demo",
        sha,
        "refs/heads/agent-audit",
        max_attempts,
    )
    run.status = status
    run.attempts = attempts
    run.heartbeat_at = heartbeat_at
    return run


def test_service_creates_idempotently(session: Session) -> None:
    service = _service(session)

    first, created = service.create_or_get(
        "acme/demo",
        "a" * 40,
        "refs/heads/agent-audit",
    )
    second, created_again = service.create_or_get(
        "acme/demo",
        "a" * 40,
        "refs/heads/agent-audit",
    )

    assert created is True
    assert created_again is False
    assert first.id == second.id

    events = service.list_events(first.id, 100)
    assert len(events) == 1
    assert events[0].stage == "queued"


def test_service_claims_and_completes(session: Session) -> None:
    repo = _repo(session)
    service = _service(session)
    repo.create(_new_run(sha="d" * 40))

    claimed = service.claim_next("test-worker")
    assert claimed is not None
    assert claimed.status == RunStatus.running
    assert claimed.attempts == 1
    assert claimed.worker_id == "test-worker"

    completed = service.complete(
        claimed,
        RunOutcome(
            status=RunStatus.completed,
            summary="ok",
            findings_count=2,
        ),
    )
    assert completed.status == RunStatus.completed
    assert completed.findings_count == 2
    assert completed.finished_at is not None

    events = service.list_events(completed.id, 100)
    stages = {event.stage for event in events}
    assert {"claimed", "finished"} <= stages


def test_claim_returns_none_when_queue_is_empty(session: Session) -> None:
    assert _service(session).claim_next("test-worker") is None


def test_stale_run_is_requeued(session: Session) -> None:
    repo = _repo(session)
    service = _service(session)
    run = _new_run(
        sha="e" * 40,
        status=RunStatus.running,
        attempts=1,
        heartbeat_at=utcnow() - timedelta(seconds=999),
    )
    repo.create(run)

    requeued = service.requeue_stale(60)
    reloaded = service.get(run.id)

    assert requeued == 1
    assert reloaded.status == RunStatus.queued
    assert reloaded.attempts == 1
    assert reloaded.last_error == "Worker heartbeat expired; run requeued"


def test_stale_run_fails_after_retry_budget(session: Session) -> None:
    repo = _repo(session)
    service = _service(session)
    run = _new_run(
        sha="f" * 40,
        status=RunStatus.running,
        attempts=3,
        max_attempts=3,
        heartbeat_at=utcnow() - timedelta(seconds=999),
    )
    repo.create(run)

    requeued = service.requeue_stale(60)
    reloaded = service.get(run.id)

    assert requeued == 1
    assert reloaded.status == RunStatus.failed
    assert reloaded.finished_at is not None


def test_failed_attempt_is_requeued(session: Session) -> None:
    repo = _repo(session)
    service = _service(session)
    run = _new_run(
        sha="1" * 40,
        status=RunStatus.running,
        attempts=1,
        max_attempts=3,
    )
    repo.create(run)

    failed = service.fail_attempt(run, "RuntimeError: boom")

    assert failed.status == RunStatus.queued
    assert failed.last_error is not None
    assert "boom" in failed.last_error


def test_failed_attempt_stops_at_max_attempts(session: Session) -> None:
    repo = _repo(session)
    service = _service(session)
    run = _new_run(
        sha="2" * 40,
        status=RunStatus.running,
        attempts=3,
        max_attempts=3,
    )
    repo.create(run)

    failed = service.fail_attempt(run, "RuntimeError: boom")

    assert failed.status == RunStatus.failed
    assert failed.finished_at is not None
