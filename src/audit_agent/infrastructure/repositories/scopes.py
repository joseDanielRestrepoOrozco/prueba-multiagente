import json
from collections.abc import Sequence

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from audit_agent.infrastructure.models import RunScopeModel


class SqlRunScopeRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def replace(self, run_id: str, paths: Sequence[str]) -> None:
        paths_json = json.dumps(list(paths), separators=(",", ":"))
        model = self.session.get(RunScopeModel, run_id)
        if model is None:
            model = RunScopeModel(run_id=run_id, paths_json=paths_json)
        else:
            model.paths_json = paths_json

        self.session.add(model)
        try:
            self.session.commit()
        except IntegrityError:
            self.session.rollback()
            raise

    def get(self, run_id: str) -> tuple[str, ...]:
        model = self.session.get(RunScopeModel, run_id)
        if model is None:
            return ()

        try:
            decoded = json.loads(model.paths_json)
        except (TypeError, ValueError):
            return ()

        if not isinstance(decoded, list):
            return ()

        return tuple(item for item in decoded if isinstance(item, str))
