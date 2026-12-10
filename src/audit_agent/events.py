import json
from typing import Any

from sqlmodel import Session

from audit_agent.models import RunEvent


def add_event(
    session: Session,
    run_id: str,
    stage: str,
    message: str,
    *,
    level: str = "info",
    data: dict[str, Any] | None = None,
) -> RunEvent:
    """Stage an event in the current transaction.

    Callers own the commit so state changes and their event stay atomic.
    """

    event = RunEvent(
        run_id=run_id,
        stage=stage,
        message=message,
        level=level,
        data_json=json.dumps(data, ensure_ascii=False, default=str) if data else None,
    )
    session.add(event)
    return event
