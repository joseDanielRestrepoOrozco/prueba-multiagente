from sqlmodel import Session, select

from audit_agent.domain.entities import AuditRun, Finding, RunEvent
from audit_agent.domain.enums import Dimension, Severity
from audit_agent.domain.findings import SEVERITY_RANK
from audit_agent.infrastructure.mappers import (
    event_to_domain,
    finding_to_domain,
    run_to_domain,
)
from audit_agent.infrastructure.models import (
    AuditRunModel,
    FindingModel,
    RunEventModel,
)

MAX_LIMIT = 100


def _clamp(limit: int) -> int:
    return max(1, min(limit, MAX_LIMIT))


class SqlAuditReader:
    """Read-only audit queries for the conversational agent.

    It deliberately reads the models directly instead of going through the
    mutating services: the chat agent must never change a run or a finding.
    """

    def __init__(self, session: Session) -> None:
        self.session = session

    def recent_runs(self, limit: int) -> list[AuditRun]:
        models = self.session.exec(
            select(AuditRunModel).order_by(AuditRunModel.created_at.desc()).limit(_clamp(limit))
        ).all()
        return [run_to_domain(model) for model in models]

    def get_run(self, run_id: str) -> AuditRun | None:
        model = self.session.get(AuditRunModel, run_id)
        return run_to_domain(model) if model is not None else None

    def latest_run_for_repo(self, repo_full_name: str) -> AuditRun | None:
        model = self.session.exec(
            select(AuditRunModel)
            .where(AuditRunModel.repo_full_name == repo_full_name)
            .order_by(AuditRunModel.created_at.desc())
            .limit(1)
        ).first()
        return run_to_domain(model) if model is not None else None

    def run_findings(
        self,
        run_id: str,
        *,
        severity: Severity | None = None,
        dimension: Dimension | None = None,
        limit: int = 50,
    ) -> list[Finding]:
        statement = select(FindingModel).where(FindingModel.run_id == run_id)
        if severity is not None:
            statement = statement.where(FindingModel.severity == severity)
        if dimension is not None:
            statement = statement.where(FindingModel.dimension == dimension)
        models = self.session.exec(statement).all()
        findings = sorted(
            (finding_to_domain(model) for model in models),
            key=lambda finding: (
                SEVERITY_RANK[finding.severity],
                finding.file_path,
                finding.line_start,
            ),
        )
        return findings[: _clamp(limit)]

    def get_finding(self, finding_id: str) -> Finding | None:
        model = self.session.get(FindingModel, finding_id)
        return finding_to_domain(model) if model is not None else None

    def run_events(self, run_id: str, limit: int = 50) -> list[RunEvent]:
        models = self.session.exec(
            select(RunEventModel)
            .where(RunEventModel.run_id == run_id)
            .order_by(RunEventModel.created_at)
            .limit(_clamp(limit))
        ).all()
        return [event_to_domain(model) for model in models]
