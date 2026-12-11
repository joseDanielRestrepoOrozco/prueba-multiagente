"""Read-only tools the conversational agent uses to answer audit questions.

The tool payloads never include stored evidence snippets: the chat answers with
paths, line ranges, impact and remediation, so a conversation cannot leak
repository source or secret values.
"""

import json
from dataclasses import dataclass

from pydantic_ai import RunContext

from audit_agent.domain.entities import AuditRun, Finding, RunEvent
from audit_agent.domain.enums import Dimension, Severity
from audit_agent.domain.queries import AuditReader


@dataclass(slots=True)
class ChatContext:
    """Dependencies injected into every chat tool call."""

    reader: AuditReader
    max_runs: int = 10
    max_findings: int = 40
    max_events: int = 50


def _dumps(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _error(message: str) -> str:
    return _dumps({"error": message})


def run_payload(run: AuditRun) -> dict:
    return {
        "id": run.id,
        "repo_full_name": run.repo_full_name,
        "commit_sha": run.commit_sha,
        "ref": run.ref,
        "status": run.status.value,
        "summary": run.summary,
        "findings_count": run.findings_count,
        "prompt_tokens": run.prompt_tokens,
        "completion_tokens": run.completion_tokens,
        "cost_usd": run.cost_usd,
        "created_at": run.created_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "last_error": run.last_error,
    }


def finding_payload(finding: Finding) -> dict:
    return {
        "id": finding.id,
        "run_id": finding.run_id,
        "dimension": finding.dimension.value,
        "severity": finding.severity.value,
        "title": finding.title,
        "file_path": finding.file_path,
        "line_start": finding.line_start,
        "line_end": finding.line_end,
        "root_cause": finding.root_cause,
        "impact": finding.impact,
        "remediation": finding.remediation,
        "confidence": finding.confidence,
        "evidence_verified": finding.evidence_verified,
    }


def event_payload(event: RunEvent) -> dict:
    return {
        "created_at": event.created_at.isoformat(),
        "level": event.level,
        "stage": event.stage,
        "message": event.message,
    }


def recent_runs_response(reader: AuditReader, limit: int) -> str:
    runs = reader.recent_runs(limit)
    return _dumps({"runs": [run_payload(run) for run in runs], "count": len(runs)})


def run_response(reader: AuditReader, run_id: str) -> str:
    run = reader.get_run(run_id)
    if run is None:
        return _error(f"run {run_id!r} was not found")
    return _dumps({"run": run_payload(run)})


def latest_run_response(reader: AuditReader, repo_full_name: str) -> str:
    run = reader.latest_run_for_repo(repo_full_name)
    if run is None:
        return _error(f"no run exists for repository {repo_full_name!r}")
    return _dumps({"run": run_payload(run)})


def findings_response(
    reader: AuditReader,
    run_id: str,
    severity: str | None,
    dimension: str | None,
    limit: int,
) -> str:
    if reader.get_run(run_id) is None:
        return _error(f"run {run_id!r} was not found")
    try:
        severity_filter = Severity(severity) if severity else None
        dimension_filter = Dimension(dimension) if dimension else None
    except ValueError:
        return _error("severity must be one of critical, high, medium, low, info")
    findings = reader.run_findings(
        run_id,
        severity=severity_filter,
        dimension=dimension_filter,
        limit=limit,
    )
    return _dumps(
        {
            "run_id": run_id,
            "count": len(findings),
            "findings": [finding_payload(finding) for finding in findings],
        }
    )


def finding_response(reader: AuditReader, finding_id: str) -> str:
    finding = reader.get_finding(finding_id)
    if finding is None:
        return _error(f"finding {finding_id!r} was not found")
    return _dumps({"finding": finding_payload(finding)})


def events_response(reader: AuditReader, run_id: str, limit: int) -> str:
    if reader.get_run(run_id) is None:
        return _error(f"run {run_id!r} was not found")
    events = reader.run_events(run_id, limit)
    return _dumps({"run_id": run_id, "events": [event_payload(event) for event in events]})


def list_recent_runs(ctx: RunContext[ChatContext], limit: int = 5) -> str:
    """List the most recent audit runs, newest first.

    Args:
        limit: Maximum number of runs to return (1-10).
    """
    return recent_runs_response(ctx.deps.reader, min(max(1, limit), ctx.deps.max_runs))


def get_run(ctx: RunContext[ChatContext], run_id: str) -> str:
    """Fetch one audit run by its id, including status, summary, cost and errors.

    Args:
        run_id: The run id exactly as returned by another tool.
    """
    return run_response(ctx.deps.reader, run_id)


def latest_run_for_repo(ctx: RunContext[ChatContext], repo_full_name: str) -> str:
    """Fetch the newest audit run for a repository.

    Args:
        repo_full_name: Repository in owner/name form, for example acme/payments.
    """
    return latest_run_response(ctx.deps.reader, repo_full_name)


def list_run_findings(
    ctx: RunContext[ChatContext],
    run_id: str,
    severity: str | None = None,
    dimension: str | None = None,
    limit: int = 20,
) -> str:
    """List the findings of one run with root cause, impact and remediation.

    Args:
        run_id: The run id.
        severity: Optional filter: critical, high, medium, low or info.
        dimension: Optional filter: security, quality or testing.
        limit: Maximum findings to return (1-40).
    """
    return findings_response(
        ctx.deps.reader,
        run_id,
        severity,
        dimension,
        min(max(1, limit), ctx.deps.max_findings),
    )


def get_finding(ctx: RunContext[ChatContext], finding_id: str) -> str:
    """Fetch one finding by id to explain how to fix it.

    Args:
        finding_id: The finding id exactly as returned by another tool.
    """
    return finding_response(ctx.deps.reader, finding_id)


def list_run_events(ctx: RunContext[ChatContext], run_id: str, limit: int = 20) -> str:
    """List the activity log of one run, oldest first.

    Args:
        run_id: The run id.
        limit: Maximum events to return (1-50).
    """
    return events_response(ctx.deps.reader, run_id, min(max(1, limit), ctx.deps.max_events))
