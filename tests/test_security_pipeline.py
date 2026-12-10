from dataclasses import dataclass

from sqlmodel import Session

from audit_agent.composition import (
    build_audit_service,
    build_finding_service,
    build_run_service,
)
from audit_agent.domain.enums import Dimension, RunStatus, Severity
from audit_agent.domain.findings import AgentReviewResult, FindingDraft
from audit_agent.domain.snapshots import TextReader
from audit_agent.infrastructure.github import LocalSnapshotFetcher
from audit_agent.infrastructure.inventory import Inventory

AWS_EXAMPLE_KEY = "AKIA" + "IOSFODNN7EXAMPLE"


@dataclass(slots=True)
class FakeSecurityReviewer:
    result: AgentReviewResult | None = None
    error: Exception | None = None
    calls: int = 0

    def review(
        self,
        run,  # noqa: ANN001 - protocol shape
        inventory: Inventory,
        reader: TextReader,
    ) -> AgentReviewResult:
        self.calls += 1
        if self.error is not None:
            raise self.error
        assert self.result is not None
        return self.result


def _write_repo(root) -> None:
    (root / "app.py").write_text(
        "# Demo repository\n"
        "def run(user_input):\n"
        "    return eval(user_input)\n"
        f'AWS_ACCESS_KEY_ID = "{AWS_EXAMPLE_KEY}"\n',
        encoding="utf-8",
    )
    (root / "README.md").write_text("# Demo\n", encoding="utf-8")


def _agent_draft(line_start: int = 3) -> FindingDraft:
    return FindingDraft(
        dimension=Dimension.security,
        severity=Severity.critical,
        rule_id="eval-use",
        title="Untrusted input reaches eval",
        file_path="app.py",
        line_start=line_start,
        line_end=line_start,
        evidence="return eval(user_input)",
        root_cause="Dynamic evaluation of untrusted input",
        impact="Remote code execution",
        remediation="Parse the input instead of evaluating it",
        confidence=0.93,
        evidence_verified=True,
    )


def _agent_result(drafts: list[FindingDraft] | None = None) -> AgentReviewResult:
    drafts = drafts or [_agent_draft()]
    return AgentReviewResult(
        drafts=drafts,
        summary="One critical issue",
        reported=len(drafts) + 1,
        rejected=1,
        corrections=1,
        prompt_tokens=120,
        completion_tokens=30,
        cost_usd=0.001,
    )


def _execute(session: Session, tmp_path, reviewer: FakeSecurityReviewer | None):
    _write_repo(tmp_path)
    run_service = build_run_service(session)
    audit_service = build_audit_service(
        session,
        fetcher=LocalSnapshotFetcher(tmp_path),
        security_agent=reviewer,
    )
    run, _ = run_service.create_or_get(
        "acme/demo",
        "e" * 40,
        "refs/heads/agent-audit",
    )
    return run_service, audit_service, run


def test_pipeline_persists_agent_findings_and_charges_usage(
    session: Session,
    tmp_path,
) -> None:
    reviewer = FakeSecurityReviewer(result=_agent_result())
    run_service, audit_service, run = _execute(session, tmp_path, reviewer)

    outcome = audit_service.execute(run)

    assert reviewer.calls == 1
    assert outcome.status == RunStatus.completed
    assert "Agent: 2 reported, 1 verified, 1 rejected" in outcome.summary
    assert outcome.prompt_tokens == 120
    assert outcome.completion_tokens == 30
    assert outcome.cost_usd == 0.001

    findings = build_finding_service(session).list_by_run(run.id)
    assert any(finding.title == "Untrusted input reaches eval" for finding in findings)
    assert any(finding.rule_id == "aws_access_key" for finding in findings)

    reloaded = run_service.get(run.id)
    assert reloaded.prompt_tokens == 120
    assert reloaded.completion_tokens == 30
    assert reloaded.cost_usd == 0.001

    events = run_service.list_events(run.id, 200)
    agent_event = next(event for event in events if event.stage == "analyze_security_agent")
    assert agent_event.data is not None
    assert agent_event.data["reported"] == 2
    assert agent_event.data["verified"] == 1
    assert agent_event.data["rejected"] == 1
    assert agent_event.data["corrections"] == 1
    assert agent_event.data["cost_usd"] == 0.001


def test_pipeline_marks_partial_when_agent_fails(session: Session, tmp_path) -> None:
    reviewer = FakeSecurityReviewer(error=RuntimeError("provider down"))
    run_service, audit_service, run = _execute(session, tmp_path, reviewer)

    outcome = audit_service.execute(run)

    assert outcome.status == RunStatus.partial
    assert "Security agent failed; deterministic results were preserved" in outcome.summary
    assert outcome.findings_count >= 1
    assert outcome.prompt_tokens == 0

    findings = build_finding_service(session).list_by_run(run.id)
    assert any(finding.rule_id == "aws_access_key" for finding in findings)

    reloaded = run_service.get(run.id)
    assert reloaded.status == RunStatus.partial
    assert reloaded.last_error is None

    events = run_service.list_events(run.id, 200)
    failure = next(event for event in events if event.stage == "analyze_security_agent")
    assert failure.level == "error"
    assert "provider down" in failure.message


def test_pipeline_skips_agent_when_not_configured(session: Session, tmp_path) -> None:
    run_service, audit_service, run = _execute(session, tmp_path, None)

    outcome = audit_service.execute(run)

    assert outcome.status == RunStatus.completed
    assert outcome.summary == (
        "Security scan completed: 2 files scanned, 1 finding(s) "
        "(critical: 1, high: 0, medium: 0)."
    )

    events = run_service.list_events(run.id, 200)
    skipped = next(event for event in events if event.stage == "analyze_security_agent")
    assert "skipped" in skipped.message
    assert skipped.level == "info"


def test_agentless_validate_event_keeps_baseline_wording(session: Session, tmp_path) -> None:
    run_service, audit_service, run = _execute(session, tmp_path, None)

    audit_service.execute(run)

    events = {event.stage: event for event in run_service.list_events(run.id, 200)}
    assert events["validate"].message == "Persisted 1 new finding(s); 1 total"
