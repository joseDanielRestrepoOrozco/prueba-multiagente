from fastapi import HTTPException, Request, Response, status
from pydantic import ValidationError

from audit_agent.api.presenters import (
    event_to_read,
    finding_to_read,
    run_to_read,
    usage_to_read,
)
from audit_agent.api.schemas import (
    FindingRead,
    RunCreate,
    RunEventRead,
    RunRead,
    UsageRead,
)
from audit_agent.api.security import verify_signature
from audit_agent.domain.enums import Dimension, Severity
from audit_agent.services.finding_service import FindingService
from audit_agent.services.run_service import RunService
from audit_agent.services.usage_service import UsageService


class HealthController:
    def health(self) -> dict[str, str]:
        return {"status": "ok"}


class RunController:
    def __init__(
        self,
        *,
        runs: RunService,
        findings: FindingService,
        webhook_secret: str,
    ) -> None:
        self.runs = runs
        self.findings = findings
        self.webhook_secret = webhook_secret

    async def create_run(self, request: Request, response: Response) -> RunRead:
        body = await request.body()
        verify_signature(
            body,
            request.headers.get("X-Audit-Signature"),
            self.webhook_secret,
        )

        try:
            payload = RunCreate.model_validate_json(body)
        except ValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=exc.errors(),
            ) from exc

        run, created = self.runs.create_or_get(
            payload.repo_full_name,
            payload.commit_sha,
            payload.ref,
            payload.paths,
        )
        if created:
            response.status_code = status.HTTP_202_ACCEPTED
            response.headers["Location"] = f"/api/v1/runs/{run.id}"
        else:
            response.status_code = status.HTTP_200_OK
        return run_to_read(run)

    def list_runs(self, limit: int) -> list[RunRead]:
        return [run_to_read(run) for run in self.runs.list_recent(limit)]

    def get_run(self, run_id: str) -> RunRead:
        return run_to_read(self.runs.get(run_id))

    def get_run_events(self, run_id: str, limit: int) -> list[RunEventRead]:
        return [event_to_read(event) for event in self.runs.list_events(run_id, limit)]

    def get_run_findings(
        self,
        run_id: str,
        severity: Severity | None,
        dimension: Dimension | None,
    ) -> list[FindingRead]:
        self.runs.get(run_id)
        return [
            finding_to_read(finding)
            for finding in self.findings.list_by_run(run_id, severity, dimension)
        ]


class FindingController:
    def __init__(self, findings: FindingService) -> None:
        self.findings = findings

    def get_finding(self, finding_id: str) -> FindingRead:
        return finding_to_read(self.findings.get(finding_id))


class UsageController:
    def __init__(self, usage: UsageService) -> None:
        self.usage = usage

    def get_usage(self, days: int, runs_per_month: int) -> UsageRead:
        return usage_to_read(self.usage.report(days=days, runs_per_month=runs_per_month))
