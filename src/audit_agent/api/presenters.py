from audit_agent.api.schemas import (
    FindingRead,
    RunEventRead,
    RunRead,
    RunUsage,
    UsageAuditRead,
    UsageChatRead,
    UsageProjectionRead,
    UsageRead,
)
from audit_agent.domain.entities import AuditRun, Finding, RunEvent
from audit_agent.domain.usage import UsageReport


def run_to_read(run: AuditRun) -> RunRead:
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


def event_to_read(event: RunEvent) -> RunEventRead:
    return RunEventRead(
        id=int(event.id or 0),
        created_at=event.created_at,
        level=event.level,
        stage=event.stage,
        message=event.message,
        data=event.data,
    )


def finding_to_read(finding: Finding) -> FindingRead:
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


def usage_to_read(report: UsageReport) -> UsageRead:
    audit = report.audit
    return UsageRead(
        window_days=report.window_days,
        audit=UsageAuditRead(
            runs=audit.runs,
            completed=audit.completed,
            failed=audit.failed,
            partial=audit.partial,
            findings=audit.findings,
            prompt_tokens=audit.prompt_tokens,
            completion_tokens=audit.completion_tokens,
            cost_usd=audit.cost_usd,
        ),
        chat=UsageChatRead(
            prompt_tokens=report.chat_prompt_tokens,
            completion_tokens=report.chat_completion_tokens,
            cost_usd=report.chat_cost_usd,
        ),
        cost_per_run_usd=report.cost_per_run_usd,
        projections=[
            UsageProjectionRead(
                runs_per_month=projection.runs_per_month,
                projected_audit_cost_usd=projection.projected_audit_cost_usd,
            )
            for projection in report.projections
        ],
        projected_chat_cost_usd=report.projected_chat_cost_usd,
    )
