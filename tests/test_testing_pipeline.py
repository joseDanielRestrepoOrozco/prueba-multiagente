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


@dataclass(slots=True)
class FakeReviewer:
    result: AgentReviewResult | None = None
    error: Exception | None = None

    def review(
        self,
        run,  # noqa: ANN001 - protocol shape
        inventory: Inventory,
        reader: TextReader,
    ) -> AgentReviewResult:
        if self.error is not None:
            raise self.error
        assert self.result is not None
        return self.result


def _write_repo(root) -> None:
    (root / "payments.py").write_text(
        "def charge(amount, customer):\n"
        "    if amount <= 0:\n"
        "        raise ValueError('invalid amount')\n"
        "    log.info('charging', amount)\n"
        "    return gateway.charge(amount, customer)\n",
        encoding="utf-8",
    )
    (root / "README.md").write_text("# Demo\n", encoding="utf-8")


def _draft(dimension: Dimension, severity: Severity, rule_id: str, line: int) -> FindingDraft:
    return FindingDraft(
        dimension=dimension,
        severity=severity,
        rule_id=rule_id,
        title=rule_id,
        file_path="payments.py",
        line_start=line,
        line_end=line,
        evidence="    if amount <= 0:",
        root_cause="rc",
        impact="im",
        remediation="rm",
        confidence=0.9,
        evidence_verified=True,
    )


def _result(dimension: Dimension, severity: Severity, rule_id: str, line: int, tokens):
    drafts = [_draft(dimension, severity, rule_id, line)]
    return AgentReviewResult(
        drafts=drafts,
        summary="s",
        reported=1,
        rejected=0,
        corrections=0,
        prompt_tokens=tokens[0],
        completion_tokens=tokens[1],
        cost_usd=tokens[2],
    )


def _security() -> FakeReviewer:
    return FakeReviewer(
        result=_result(Dimension.security, Severity.critical, "eval-use", 2, (100, 20, 0.001))
    )


def _quality() -> FakeReviewer:
    result = _result(
        Dimension.quality, Severity.medium, "missing-log-context", 3, (50, 10, 0.0005)
    )
    return FakeReviewer(result=result)


def _testing() -> FakeReviewer:
    result = _result(
        Dimension.testing, Severity.high, "error-path-uncovered", 4, (75, 15, 0.0003)
    )
    return FakeReviewer(result=result)


def _execute(
    session: Session,
    tmp_path,
    *,
    security_agent,
    quality_agent,
    testing_agent,
):
    _write_repo(tmp_path)
    run_service = build_run_service(session)
    audit_service = build_audit_service(
        session,
        fetcher=LocalSnapshotFetcher(tmp_path),
        security_agent=security_agent,
        quality_agent=quality_agent,
        testing_agent=testing_agent,
    )
    run, _ = run_service.create_or_get("acme/demo", "t" * 40, "refs/heads/agent-audit")
    return run_service, audit_service, run


def test_pipeline_runs_three_agents_and_sums_usage(session: Session, tmp_path) -> None:
    run_service, audit_service, run = _execute(
        session,
        tmp_path,
        security_agent=_security(),
        quality_agent=_quality(),
        testing_agent=_testing(),
    )

    outcome = audit_service.execute(run)

    assert outcome.status == RunStatus.completed
    assert (outcome.prompt_tokens, outcome.completion_tokens) == (225, 45)
    assert round(outcome.cost_usd, 6) == 0.0018
    assert "Agent: 1 reported" in outcome.summary
    assert "Quality agent: 1 reported" in outcome.summary
    assert "Testing agent: 1 reported" in outcome.summary

    findings = build_finding_service(session).list_by_run(run.id)
    assert {finding.dimension for finding in findings} == {
        Dimension.security,
        Dimension.quality,
        Dimension.testing,
    }

    events = {event.stage: event for event in run_service.list_events(run.id, 500)}
    assert events["analyze_testing_agent"].data["verified"] == 1


def test_testing_failure_keeps_other_agents_and_marks_partial(session: Session, tmp_path) -> None:
    run_service, audit_service, run = _execute(
        session,
        tmp_path,
        security_agent=_security(),
        quality_agent=_quality(),
        testing_agent=FakeReviewer(error=RuntimeError("testing provider down")),
    )

    outcome = audit_service.execute(run)

    assert outcome.status == RunStatus.partial
    assert "Testing agent failed; the remaining results were preserved." in outcome.summary
    assert outcome.prompt_tokens == 150

    findings = build_finding_service(session).list_by_run(run.id)
    assert {finding.dimension for finding in findings} == {
        Dimension.security,
        Dimension.quality,
    }

    events = run_service.list_events(run.id, 500)
    failure = next(event for event in events if event.stage == "analyze_testing_agent")
    assert failure.level == "error"
    assert "testing provider down" in failure.message


def test_testing_only_run_skips_other_agents_without_noise(session: Session, tmp_path) -> None:
    run_service, audit_service, run = _execute(
        session,
        tmp_path,
        security_agent=None,
        quality_agent=None,
        testing_agent=_testing(),
    )

    outcome = audit_service.execute(run)

    assert outcome.status == RunStatus.completed
    assert "Testing agent: 1 reported" in outcome.summary

    stages = [event.stage for event in run_service.list_events(run.id, 500)]
    assert "analyze_testing_agent" in stages
    assert "analyze_quality_agent" not in stages


def test_three_agent_failures_use_one_joined_sentence(session: Session, tmp_path) -> None:
    _, audit_service, run = _execute(
        session,
        tmp_path,
        security_agent=FakeReviewer(error=RuntimeError("s")),
        quality_agent=FakeReviewer(error=RuntimeError("q")),
        testing_agent=FakeReviewer(error=RuntimeError("t")),
    )

    outcome = audit_service.execute(run)

    assert outcome.status == RunStatus.partial
    assert (
        "Security agent, Quality agent and Testing agent failed; "
        "the remaining results were preserved." in outcome.summary
    )
