from typing import Annotated

from fastapi import Depends
from sqlmodel import Session

from audit_agent.api.controllers import (
    FindingController,
    HealthController,
    RunController,
    UsageController,
)
from audit_agent.composition import (
    build_finding_service,
    build_run_service,
    build_usage_service,
)
from audit_agent.infrastructure.config import settings
from audit_agent.infrastructure.db import get_session

SessionDep = Annotated[Session, Depends(get_session)]


def get_health_controller() -> HealthController:
    return HealthController()


def get_run_controller(session: SessionDep) -> RunController:
    return RunController(
        runs=build_run_service(session),
        findings=build_finding_service(session),
        webhook_secret=settings.webhook_secret,
    )


def get_finding_controller(session: SessionDep) -> FindingController:
    return FindingController(build_finding_service(session))


def get_usage_controller(session: SessionDep) -> UsageController:
    return UsageController(build_usage_service(session))
