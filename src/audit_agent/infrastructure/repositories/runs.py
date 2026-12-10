from datetime import datetime

from sqlalchemy import func, or_, update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from audit_agent.domain.entities import AuditRun
from audit_agent.domain.enums import RunStatus
from audit_agent.domain.errors import DuplicateRunError, RunNotFoundError
from audit_agent.domain.time import utcnow
from audit_agent.infrastructure.mappers import apply_run, run_to_domain, run_to_model
from audit_agent.infrastructure.models import AuditRunModel


class SqlRunRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create(self, run: AuditRun) -> AuditRun:
        model = run_to_model(run)
        self.session.add(model)
        try:
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise DuplicateRunError(
                f"Run already exists for {run.repo_full_name}@{run.commit_sha}"
            ) from exc

        self.session.refresh(model)
        return run_to_domain(model)

    def get(self, run_id: str) -> AuditRun | None:
        model = self.session.get(AuditRunModel, run_id)
        return run_to_domain(model) if model is not None else None

    def get_by_repo_and_sha(
        self,
        repo_full_name: str,
        commit_sha: str,
    ) -> AuditRun | None:
        model = self.session.exec(
            select(AuditRunModel).where(
                AuditRunModel.repo_full_name == repo_full_name,
                AuditRunModel.commit_sha == commit_sha,
            )
        ).first()
        return run_to_domain(model) if model is not None else None

    def list_recent(self, limit: int) -> list[AuditRun]:
        models = self.session.exec(
            select(AuditRunModel).order_by(AuditRunModel.created_at.desc()).limit(limit)
        ).all()
        return [run_to_domain(model) for model in models]

    def list_stale(self, cutoff: datetime) -> list[AuditRun]:
        models = self.session.exec(
            select(AuditRunModel).where(
                AuditRunModel.status == RunStatus.running,
                or_(
                    AuditRunModel.heartbeat_at.is_(None),
                    AuditRunModel.heartbeat_at < cutoff,
                ),
            )
        ).all()
        return [run_to_domain(model) for model in models]

    def claim_next(self, worker_id: str) -> AuditRun | None:
        """Atomically move the oldest queued run to running.

        SQLite has no SKIP LOCKED, so the guard is the UPDATE condition on the
        current status. If two workers race, only one gets rowcount == 1.
        """

        candidate = self.session.exec(
            select(AuditRunModel)
            .where(AuditRunModel.status == RunStatus.queued)
            .order_by(AuditRunModel.created_at)
            .limit(1)
        ).first()
        if candidate is None:
            return None

        now = utcnow()
        result = self.session.execute(
            update(AuditRunModel)
            .where(
                AuditRunModel.id == candidate.id,
                AuditRunModel.status == RunStatus.queued,
            )
            .values(
                status=RunStatus.running,
                attempts=AuditRunModel.attempts + 1,
                worker_id=worker_id,
                locked_at=now,
                heartbeat_at=now,
                started_at=func.coalesce(AuditRunModel.started_at, now),
                last_error=None,
            )
            .execution_options(synchronize_session=False)
        )
        self.session.commit()

        if result.rowcount != 1:
            return None

        self.session.refresh(candidate)
        return run_to_domain(candidate)

    def save(self, run: AuditRun) -> AuditRun:
        model = self.session.get(AuditRunModel, run.id)
        if model is None:
            raise RunNotFoundError(run.id)

        apply_run(model, run)
        self.session.add(model)
        self.session.commit()
        self.session.refresh(model)
        return run_to_domain(model)
