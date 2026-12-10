from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status

from audit_agent.api.controllers import (
    FindingController,
    HealthController,
    RunController,
)
from audit_agent.api.dependencies import (
    get_finding_controller,
    get_health_controller,
    get_run_controller,
)
from audit_agent.api.schemas import (
    FindingRead,
    RunEventRead,
    RunRead,
)
from audit_agent.domain.enums import Dimension, Severity

router = APIRouter()

HealthControllerDep = Annotated[HealthController, Depends(get_health_controller)]
RunControllerDep = Annotated[RunController, Depends(get_run_controller)]
FindingControllerDep = Annotated[FindingController, Depends(get_finding_controller)]


@router.get("/health")
def health(controller: HealthControllerDep) -> dict[str, str]:
    return controller.health()


@router.post(
    "/runs",
    response_model=RunRead,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_run(
    request: Request,
    response: Response,
    controller: RunControllerDep,
) -> RunRead:
    return await controller.create_run(request, response)


@router.get("/runs", response_model=list[RunRead])
def list_runs(
    controller: RunControllerDep,
    limit: int = Query(default=20, ge=1, le=100),
) -> list[RunRead]:
    return controller.list_runs(limit)


@router.get("/runs/{run_id}", response_model=RunRead)
def get_run(
    run_id: str,
    controller: RunControllerDep,
) -> RunRead:
    return controller.get_run(run_id)


@router.get("/runs/{run_id}/events", response_model=list[RunEventRead])
def get_run_events(
    run_id: str,
    controller: RunControllerDep,
    limit: int = Query(default=200, ge=1, le=1000),
) -> list[RunEventRead]:
    return controller.get_run_events(run_id, limit)


@router.get("/runs/{run_id}/findings", response_model=list[FindingRead])
def get_run_findings(
    run_id: str,
    controller: RunControllerDep,
    severity: Severity | None = None,
    dimension: Dimension | None = None,
) -> list[FindingRead]:
    return controller.get_run_findings(run_id, severity, dimension)


@router.get("/findings/{finding_id}", response_model=FindingRead)
def get_finding(
    finding_id: str,
    controller: FindingControllerDep,
) -> FindingRead:
    return controller.get_finding(finding_id)
