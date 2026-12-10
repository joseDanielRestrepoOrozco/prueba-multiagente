from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from audit_agent.domain.entities import Finding
from audit_agent.domain.enums import Dimension, Severity
from audit_agent.infrastructure.mappers import finding_to_domain, finding_to_model
from audit_agent.infrastructure.models import FindingModel


class SqlFindingRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list_by_run(
        self,
        run_id: str,
        severity: Severity | None = None,
        dimension: Dimension | None = None,
    ) -> list[Finding]:
        statement = select(FindingModel).where(FindingModel.run_id == run_id)
        if severity is not None:
            statement = statement.where(FindingModel.severity == severity)
        if dimension is not None:
            statement = statement.where(FindingModel.dimension == dimension)

        models = self.session.exec(statement).all()
        return [finding_to_domain(model) for model in models]

    def get(self, finding_id: str) -> Finding | None:
        model = self.session.get(FindingModel, finding_id)
        return finding_to_domain(model) if model is not None else None

    def fingerprints_for_run(self, run_id: str) -> set[str]:
        return set(
            self.session.exec(
                select(FindingModel.fingerprint).where(FindingModel.run_id == run_id)
            ).all()
        )

    def save_many(self, findings: list[Finding]) -> int:
        for finding in findings:
            self.session.add(finding_to_model(finding))
        try:
            self.session.commit()
        except IntegrityError:
            self.session.rollback()
            raise
        return len(findings)
