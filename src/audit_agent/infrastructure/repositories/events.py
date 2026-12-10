from sqlmodel import Session, select

from audit_agent.domain.entities import RunEvent
from audit_agent.infrastructure.mappers import event_data_json, event_to_domain
from audit_agent.infrastructure.models import RunEventModel


class SqlEventRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, event: RunEvent) -> RunEvent:
        model = RunEventModel(
            run_id=event.run_id,
            created_at=event.created_at,
            level=event.level,
            stage=event.stage,
            message=event.message,
            data_json=event_data_json(event),
        )
        self.session.add(model)
        self.session.commit()
        self.session.refresh(model)
        return event_to_domain(model)

    def list_by_run(self, run_id: str, limit: int) -> list[RunEvent]:
        models = self.session.exec(
            select(RunEventModel)
            .where(RunEventModel.run_id == run_id)
            .order_by(RunEventModel.created_at)
            .limit(limit)
        ).all()
        return [event_to_domain(model) for model in models]
