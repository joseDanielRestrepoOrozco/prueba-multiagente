"""S4: every finished status notifies, including a run that exhausts retries."""

from sqlmodel import Session

from audit_agent.composition import build_audit_service, build_run_service
from audit_agent.domain.entities import AuditRun, Finding
from audit_agent.domain.enums import Dimension, RunStatus, Severity
from audit_agent.domain.notifications import build_completion_message
from audit_agent.domain.outcomes import RunOutcome


class RecordingNotifier:
    def __init__(self) -> None:
        self.texts: list[str] = []

    def send(self, text: str) -> None:
        self.texts.append(text)


class ExplodingFetcher:
    def fetch(self, repo_full_name: str, commit_sha: str) -> None:
        raise RuntimeError("snapshot unavailable")


def test_every_finished_status_notifies(session: Session) -> None:
    notifier = RecordingNotifier()
    run_service = build_run_service(session)
    audit_service = build_audit_service(
        session,
        fetcher=ExplodingFetcher(),
        notifier=notifier,
    )
    run, _ = run_service.create_or_get("acme/demo", "a" * 40, "refs/heads/agent-audit")
    run_id = run.id
    for _ in range(run.max_attempts):
        claimed = run_service.claim_next("worker-1")
        if claimed is None:
            break
        audit_service.execute(claimed)

    assert run_service.get(run_id).status is RunStatus.failed
    assert len(notifier.texts) == 1
    assert notifier.texts[0].startswith("FAILED")


def test_severity_breakdown_counts_low_findings() -> None:
    run = AuditRun.new("acme/demo", "b" * 40, "refs/heads/agent-audit", 3)
    finding = Finding.new(
        run_id=run.id,
        dimension=Dimension.quality,
        severity=Severity.low,
        rule_id=None,
        title="Minor issue",
        file_path="a.py",
        line_start=1,
        line_end=None,
        evidence="e",
        root_cause="r",
        impact="i",
        remediation="re",
        confidence=0.5,
        evidence_verified=True,
        fingerprint="fp",
    )
    text = build_completion_message(
        run,
        [finding],
        RunOutcome(status=RunStatus.completed, summary="s", findings_count=1),
    )
    assert "low: 1" in text
