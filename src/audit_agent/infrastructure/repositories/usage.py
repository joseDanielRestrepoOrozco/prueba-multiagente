from datetime import datetime

from sqlalchemy import func
from sqlmodel import Session, select

from audit_agent.domain.enums import RunStatus
from audit_agent.domain.usage import UsageTotals
from audit_agent.infrastructure.models import AuditRunModel


class SqlUsageRepository:
    """Aggregate cost and activity counters over the stored audit runs."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def totals_since(self, since: datetime) -> UsageTotals:
        statement = select(
            func.count(AuditRunModel.id),
            func.count(AuditRunModel.id).filter(AuditRunModel.status == RunStatus.completed),
            func.count(AuditRunModel.id).filter(AuditRunModel.status == RunStatus.failed),
            func.count(AuditRunModel.id).filter(AuditRunModel.status == RunStatus.partial),
            func.coalesce(func.sum(AuditRunModel.findings_count), 0),
            func.coalesce(func.sum(AuditRunModel.prompt_tokens), 0),
            func.coalesce(func.sum(AuditRunModel.completion_tokens), 0),
            func.coalesce(func.sum(AuditRunModel.cost_usd), 0.0),
        ).where(AuditRunModel.created_at >= since)

        row = self.session.exec(statement).one()
        runs, completed, failed, partial, findings, prompt, completion, cost = row
        return UsageTotals(
            runs=int(runs or 0),
            completed=int(completed or 0),
            failed=int(failed or 0),
            partial=int(partial or 0),
            findings=int(findings or 0),
            prompt_tokens=int(prompt or 0),
            completion_tokens=int(completion or 0),
            cost_usd=float(cost or 0.0),
        )
