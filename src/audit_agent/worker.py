import logging
import os
import signal
import socket
import threading
import time
from datetime import timedelta

from sqlalchemy import func, or_, update
from sqlmodel import Session, select

from audit_agent.config import settings
from audit_agent.db import engine, init_db
from audit_agent.events import add_event
from audit_agent.models import AuditRun, RunStatus, utcnow
from audit_agent.pipeline import AuditPipeline, RunOutcome, build_pipeline

logger = logging.getLogger("audit_agent.worker")


def claim_next_run(session: Session, worker_id: str) -> AuditRun | None:
    """Atomically move the oldest queued run to running.

    SQLite has no SKIP LOCKED, so the guard is the UPDATE condition on the
    current status. If two workers race, only one gets rowcount == 1.
    """

    candidate = session.exec(
        select(AuditRun)
        .where(AuditRun.status == RunStatus.queued)
        .order_by(AuditRun.created_at)
        .limit(1)
    ).first()
    if candidate is None:
        return None

    now = utcnow()
    result = session.execute(
        update(AuditRun)
        .where(
            AuditRun.id == candidate.id,
            AuditRun.status == RunStatus.queued,
        )
        .values(
            status=RunStatus.running,
            attempts=AuditRun.attempts + 1,
            worker_id=worker_id,
            locked_at=now,
            heartbeat_at=now,
            started_at=func.coalesce(AuditRun.started_at, now),
            last_error=None,
        )
        .execution_options(synchronize_session=False)
    )
    session.commit()

    if result.rowcount != 1:
        return None

    session.refresh(candidate)
    add_event(
        session,
        candidate.id,
        "claimed",
        f"Claimed by worker {worker_id}",
        data={"attempt": candidate.attempts},
    )
    session.commit()
    return candidate


def requeue_stale_runs(
    session: Session,
    stale_after_seconds: int | None = None,
) -> int:
    """Requeue or fail runs whose worker stopped sending heartbeats."""

    cutoff = utcnow() - timedelta(
        seconds=(
            settings.run_stale_after_seconds if stale_after_seconds is None else stale_after_seconds
        )
    )
    stale_runs = session.exec(
        select(AuditRun).where(
            AuditRun.status == RunStatus.running,
            or_(
                AuditRun.heartbeat_at.is_(None),
                AuditRun.heartbeat_at < cutoff,
            ),
        )
    ).all()

    for run in stale_runs:
        if run.attempts >= run.max_attempts:
            run.status = RunStatus.failed
            run.finished_at = utcnow()
            run.last_error = "Worker heartbeat expired and retry budget exhausted"
            add_event(
                session,
                run.id,
                "reaper",
                "Run failed after stale heartbeat",
                level="error",
                data={"attempts": run.attempts},
            )
        else:
            run.status = RunStatus.queued
            run.worker_id = None
            run.locked_at = None
            run.heartbeat_at = None
            run.last_error = "Worker heartbeat expired; run requeued"
            add_event(
                session,
                run.id,
                "reaper",
                "Stale run requeued",
                level="warning",
                data={"attempts": run.attempts},
            )
        session.add(run)

    if stale_runs:
        session.commit()
    return len(stale_runs)


def execute_run(
    session: Session,
    run: AuditRun,
    pipeline: AuditPipeline,
) -> RunOutcome:
    add_event(session, run.id, "started", "Pipeline started")
    session.commit()

    try:
        outcome = pipeline.execute(run, session)
    except Exception as exc:  # noqa: BLE001 - the worker must never die on one run
        logger.exception("Run %s failed", run.id)
        run.last_error = f"{type(exc).__name__}: {exc}"

        if run.attempts < run.max_attempts:
            run.status = RunStatus.queued
            run.worker_id = None
            run.locked_at = None
            run.heartbeat_at = None
            add_event(
                session,
                run.id,
                "failed",
                f"Attempt failed; run requeued: {run.last_error}",
                level="error",
                data={"attempt": run.attempts},
            )
        else:
            run.status = RunStatus.failed
            run.finished_at = utcnow()
            add_event(
                session,
                run.id,
                "failed",
                f"Run failed: {run.last_error}",
                level="error",
                data={"attempt": run.attempts},
            )

        session.add(run)
        session.commit()
        return RunOutcome(status=run.status, summary="")

    run.status = outcome.status
    run.summary = outcome.summary
    run.findings_count = outcome.findings_count
    run.prompt_tokens += outcome.prompt_tokens
    run.completion_tokens += outcome.completion_tokens
    run.cost_usd += outcome.cost_usd
    run.finished_at = utcnow()
    run.heartbeat_at = utcnow()
    run.last_error = None
    session.add(run)
    add_event(
        session,
        run.id,
        "finished",
        f"Run finished with status {outcome.status.value}",
        data={"findings_count": outcome.findings_count},
    )
    session.commit()
    return outcome


def run_worker(stop_event: threading.Event | None = None) -> None:
    init_db()
    worker_id = f"{socket.gethostname()}:{os.getpid()}"
    pipeline = build_pipeline()
    logger.info("Worker %s started", worker_id)

    while not (stop_event and stop_event.is_set()):
        try:
            with Session(engine) as session:
                requeued = requeue_stale_runs(session)
                if requeued:
                    logger.warning("Requeued %s stale run(s)", requeued)

                run = claim_next_run(session, worker_id)
                if run is None:
                    time.sleep(settings.worker_poll_interval_seconds)
                    continue

                logger.info(
                    "Processing run %s (%s@%s)",
                    run.id,
                    run.repo_full_name,
                    run.commit_sha[:7],
                )
                outcome = execute_run(session, run, pipeline)
                if outcome.status == RunStatus.queued:
                    # A failed attempt was requeued. Give the next attempt
                    # some breathing room instead of spinning immediately.
                    time.sleep(settings.worker_poll_interval_seconds)
        except Exception:  # noqa: BLE001 - keep the worker alive
            logger.exception("Worker loop error")
            time.sleep(settings.worker_poll_interval_seconds)

    logger.info("Worker %s stopped", worker_id)


def main() -> None:
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    stop_event = threading.Event()

    def _handle_signal(signum, _frame) -> None:
        logger.info("Signal %s received; shutting down", signum)
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)
    run_worker(stop_event)


if __name__ == "__main__":
    main()
