import logging
import os
import signal
import socket
import threading
import time

from sqlmodel import Session

from audit_agent.composition import build_worker_services
from audit_agent.domain.enums import RunStatus
from audit_agent.infrastructure.config import settings
from audit_agent.infrastructure.db import engine, init_db

logger = logging.getLogger("audit_agent.worker")


def run_worker(stop_event: threading.Event | None = None) -> None:
    init_db()
    worker_id = f"{socket.gethostname()}:{os.getpid()}"
    logger.info("Worker %s started", worker_id)

    while not (stop_event and stop_event.is_set()):
        try:
            with Session(engine) as session:
                run_service, audit_service = build_worker_services(session)

                requeued = run_service.requeue_stale(
                    settings.run_stale_after_seconds,
                    on_failed=audit_service.notify_failed,
                )
                if requeued:
                    logger.warning("Requeued %s stale run(s)", requeued)

                run = run_service.claim_next(worker_id)
                if run is None:
                    time.sleep(settings.worker_poll_interval_seconds)
                    continue

                logger.info(
                    "Processing run %s (%s@%s)",
                    run.id,
                    run.repo_full_name,
                    run.commit_sha[:7],
                )
                outcome = audit_service.execute(run)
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
