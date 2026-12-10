import hashlib
import hmac
import json
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from audit_agent.config import settings
from audit_agent.db import get_session
from audit_agent.events import add_event
from audit_agent.findings import SEVERITY_RANK
from audit_agent.models import AuditRun, Dimension, Finding, RunEvent, Severity
from audit_agent.schemas import (
    FindingRead,
    RunCreate,
    RunEventRead,
    RunRead,
    RunUsage,
)

router = APIRouter()

SessionDep = Annotated[Session, Depends(get_session)]


def _verify_signature(body: bytes, signature: str | None) -> None:
    if not settings.webhook_secret:
        return
    if not signature:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-Audit-Signature header",
        )

    expected = (
        "sha256="
        + hmac.new(
            settings.webhook_secret.encode("utf-8"),
            body,
            hashlib.sha256,
        ).hexdigest()
    )
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid signature",
        )


def _to_read(run: AuditRun) -> RunRead:
    return RunRead(
        id=run.id,
        repo_full_name=run.repo_full_name,
        commit_sha=run.commit_sha,
        ref=run.ref,
        status=run.status,
        attempts=run.attempts,
        max_attempts=run.max_attempts,
        created_at=run.created_at,
        started_at=run.started_at,
        finished_at=run.finished_at,
        summary=run.summary,
        findings_count=run.findings_count,
        last_error=run.last_error,
        usage=RunUsage(
            prompt_tokens=run.prompt_tokens,
            completion_tokens=run.completion_tokens,
            cost_usd=run.cost_usd,
        ),
    )


def _event_to_read(event: RunEvent) -> RunEventRead:
    return RunEventRead(
        id=int(event.id or 0),
        created_at=event.created_at,
        level=event.level,
        stage=event.stage,
        message=event.message,
        data=json.loads(event.data_json) if event.data_json else None,
    )


def _finding_to_read(finding: Finding) -> FindingRead:
    return FindingRead(
        id=finding.id,
        run_id=finding.run_id,
        dimension=finding.dimension,
        severity=finding.severity,
        rule_id=finding.rule_id,
        title=finding.title,
        file_path=finding.file_path,
        line_start=finding.line_start,
        line_end=finding.line_end,
        evidence=finding.evidence,
        root_cause=finding.root_cause,
        impact=finding.impact,
        remediation=finding.remediation,
        confidence=finding.confidence,
        evidence_verified=finding.evidence_verified,
        created_at=finding.created_at,
    )


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post(
    "/runs",
    response_model=RunRead,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_run(
    request: Request,
    response: Response,
    session: SessionDep,
) -> RunRead:
    body = await request.body()
    _verify_signature(body, request.headers.get("X-Audit-Signature"))

    try:
        payload = RunCreate.model_validate_json(body)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=exc.errors(),
        ) from exc

    commit_sha = payload.commit_sha.lower()
    existing = session.exec(
        select(AuditRun).where(
            AuditRun.repo_full_name == payload.repo_full_name,
            AuditRun.commit_sha == commit_sha,
        )
    ).first()
    if existing is not None:
        response.status_code = status.HTTP_200_OK
        return _to_read(existing)

    run = AuditRun(
        repo_full_name=payload.repo_full_name,
        commit_sha=commit_sha,
        ref=payload.ref,
        max_attempts=settings.default_max_attempts,
    )
    session.add(run)
    add_event(session, run.id, "queued", "Run accepted and queued")

    try:
        session.commit()
    except IntegrityError:
        # Two identical requests raced. Return the winner instead of a 500.
        session.rollback()
        existing = session.exec(
            select(AuditRun).where(
                AuditRun.repo_full_name == payload.repo_full_name,
                AuditRun.commit_sha == commit_sha,
            )
        ).first()
        if existing is None:
            raise
        response.status_code = status.HTTP_200_OK
        return _to_read(existing)

    session.refresh(run)
    response.headers["Location"] = f"/api/v1/runs/{run.id}"
    return _to_read(run)


@router.get("/runs", response_model=list[RunRead])
def list_runs(
    session: SessionDep,
    limit: int = Query(default=20, ge=1, le=100),
) -> list[RunRead]:
    runs = session.exec(select(AuditRun).order_by(AuditRun.created_at.desc()).limit(limit)).all()
    return [_to_read(run) for run in runs]


@router.get("/runs/{run_id}", response_model=RunRead)
def get_run(
    run_id: str,
    session: SessionDep,
) -> RunRead:
    run = session.get(AuditRun, run_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Run not found",
        )
    return _to_read(run)


@router.get("/runs/{run_id}/events", response_model=list[RunEventRead])
def get_run_events(
    run_id: str,
    session: SessionDep,
    limit: int = Query(default=200, ge=1, le=1000),
) -> list[RunEventRead]:
    run = session.get(AuditRun, run_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Run not found",
        )

    events = session.exec(
        select(RunEvent).where(RunEvent.run_id == run_id).order_by(RunEvent.created_at).limit(limit)
    ).all()
    return [_event_to_read(event) for event in events]


@router.get("/runs/{run_id}/findings", response_model=list[FindingRead])
def get_run_findings(
    run_id: str,
    session: SessionDep,
    severity: Severity | None = None,
    dimension: Dimension | None = None,
) -> list[FindingRead]:
    run = session.get(AuditRun, run_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Run not found",
        )

    statement = select(Finding).where(Finding.run_id == run_id)
    if severity is not None:
        statement = statement.where(Finding.severity == severity)
    if dimension is not None:
        statement = statement.where(Finding.dimension == dimension)

    findings = session.exec(statement).all()
    findings.sort(
        key=lambda finding: (
            SEVERITY_RANK[finding.severity],
            finding.file_path,
            finding.line_start,
        )
    )
    return [_finding_to_read(finding) for finding in findings]


@router.get("/findings/{finding_id}", response_model=FindingRead)
def get_finding(
    finding_id: str,
    session: SessionDep,
) -> FindingRead:
    finding = session.get(Finding, finding_id)
    if finding is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Finding not found",
        )
    return _finding_to_read(finding)
