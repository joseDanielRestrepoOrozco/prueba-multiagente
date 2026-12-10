import json

from audit_agent.domain.entities import (
    AuditRun as DomainAuditRun,
)
from audit_agent.domain.entities import (
    Finding as DomainFinding,
)
from audit_agent.domain.entities import (
    RunEvent as DomainRunEvent,
)
from audit_agent.infrastructure.models import (
    AuditRunModel,
    FindingModel,
    RunEventModel,
)


def run_to_model(run: DomainAuditRun) -> AuditRunModel:
    return AuditRunModel(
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
        locked_at=run.locked_at,
        heartbeat_at=run.heartbeat_at,
        worker_id=run.worker_id,
        last_error=run.last_error,
        summary=run.summary,
        findings_count=run.findings_count,
        prompt_tokens=run.prompt_tokens,
        completion_tokens=run.completion_tokens,
        cost_usd=run.cost_usd,
    )


def apply_run(model: AuditRunModel, run: DomainAuditRun) -> None:
    model.repo_full_name = run.repo_full_name
    model.commit_sha = run.commit_sha
    model.ref = run.ref
    model.status = run.status
    model.attempts = run.attempts
    model.max_attempts = run.max_attempts
    model.created_at = run.created_at
    model.started_at = run.started_at
    model.finished_at = run.finished_at
    model.locked_at = run.locked_at
    model.heartbeat_at = run.heartbeat_at
    model.worker_id = run.worker_id
    model.last_error = run.last_error
    model.summary = run.summary
    model.findings_count = run.findings_count
    model.prompt_tokens = run.prompt_tokens
    model.completion_tokens = run.completion_tokens
    model.cost_usd = run.cost_usd


def run_to_domain(model: AuditRunModel) -> DomainAuditRun:
    return DomainAuditRun(
        id=model.id,
        repo_full_name=model.repo_full_name,
        commit_sha=model.commit_sha,
        ref=model.ref,
        status=model.status,
        attempts=model.attempts,
        max_attempts=model.max_attempts,
        created_at=model.created_at,
        started_at=model.started_at,
        finished_at=model.finished_at,
        locked_at=model.locked_at,
        heartbeat_at=model.heartbeat_at,
        worker_id=model.worker_id,
        last_error=model.last_error,
        summary=model.summary,
        findings_count=model.findings_count,
        prompt_tokens=model.prompt_tokens,
        completion_tokens=model.completion_tokens,
        cost_usd=model.cost_usd,
    )


def event_to_domain(model: RunEventModel) -> DomainRunEvent:
    data = None
    if model.data_json:
        try:
            data = json.loads(model.data_json)
        except (TypeError, json.JSONDecodeError):
            data = None

    return DomainRunEvent(
        id=model.id,
        run_id=model.run_id,
        created_at=model.created_at,
        level=model.level,
        stage=model.stage,
        message=model.message,
        data=data,
    )


def event_data_json(event: DomainRunEvent) -> str | None:
    if event.data is None:
        return None
    return json.dumps(event.data, ensure_ascii=False, default=str)


def finding_to_model(finding: DomainFinding) -> FindingModel:
    return FindingModel(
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
        fingerprint=finding.fingerprint,
        created_at=finding.created_at,
    )


def finding_to_domain(model: FindingModel) -> DomainFinding:
    return DomainFinding(
        id=model.id,
        run_id=model.run_id,
        dimension=model.dimension,
        severity=model.severity,
        rule_id=model.rule_id,
        title=model.title,
        file_path=model.file_path,
        line_start=model.line_start,
        line_end=model.line_end,
        evidence=model.evidence,
        root_cause=model.root_cause,
        impact=model.impact,
        remediation=model.remediation,
        confidence=model.confidence,
        evidence_verified=model.evidence_verified,
        fingerprint=model.fingerprint,
        created_at=model.created_at,
    )
