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
class FakeReviewer:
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
        f'AWS_ACCESS_KEY_ID = "{AWS_EXAMPLE_KEY}"\n'
        "def load(path):\n"
        "    try:\n"
        "        return open(path).read()\n"
        "    except Exception:\n"
        "        pass\n",
        encoding="utf-8",
    )
    (root / "README.md").write_text("# Demo\n", encoding="utf-8")


def _draft(
    *,
    dimension: Dimension,
    severity: Severity,
    title: str,
    line_start: int,
    evidence: str,
    rule_id: str,
) -> FindingDraft:
    return FindingDraft(
        dimension=dimension,
        severity=severity,
        rule_id=rule_id,
        title=title,
        file_path="app.py",
        line_start=line_start,
        line_end=line_start,
        evidence=evidence,
        root_cause="Root cause",
        impact="Impact",
        remediation="Remediation",
        confidence=0.9,
        evidence_verified=True,
    )


def _result(drafts: list[FindingDraft], *, tokens=(100, 20, 0.001)) -> AgentReviewResult:
    return AgentReviewResult(
        drafts=drafts,
        summary="Agent summary",
        reported=len(drafts),
        rejected=0,
        corrections=0,
        prompt_tokens=tokens[0],
        completion_tokens=tokens[1],
        cost_usd=tokens[2],
    )


def _security_result() -> AgentReviewResult:
    return _result(
        [
            _draft(
                dimension=Dimension.security,
                severity=Severity.critical,
                title="Untrusted input reaches eval",
                line_start=3,
                evidence="return eval(user_input)",
                rule_id="eval-use",
            )
        ]
    )


def _quality_result() -> AgentReviewResult:
    return _result(
        [
            _draft(
                dimension=Dimension.quality,
                severity=Severity.medium,
                title="Exception is swallowed",
                line_start=9,
                evidence="        pass",
                rule_id="swallowed-exception",
            )
        ],
        tokens=(50, 10, 0.0005),
    )


def _execute(
    session: Session,
    tmp_path,
    *,
    security_agent: FakeReviewer | None,
    quality_agent: FakeReviewer | None,
):
    _write_repo(tmp_path)
    run_service = build_run_service(session)
    audit_service = build_audit_service(
        session,
        fetcher=LocalSnapshotFetcher(tmp_path),
        security_agent=security_agent,
        quality_agent=quality_agent,
    )
    run, _ = run_service.create_or_get(
        "acme/demo",
        "q" * 40,
        "refs/heads/agent-audit",
    )
    return run_service, audit_service, run


def test_pipeline_runs_both_agents_and_sums_usage(session: Session, tmp_path) -> None:
    security = FakeReviewer(result=_security_result())
    quality = FakeReviewer(result=_quality_result())
    run_service, audit_service, run = _execute(
        session,
        tmp_path,
        security_agent=security,
        quality_agent=quality,
    )

    outcome = audit_service.execute(run)

    assert security.calls == 1
    assert quality.calls == 1
    assert outcome.status == RunStatus.completed
    assert outcome.prompt_tokens == 150
    assert outcome.completion_tokens == 30
    assert outcome.cost_usd == 0.0015
    assert "Agent: 1 reported, 1 verified, 0 rejected." in outcome.summary
    assert "Quality agent: 1 reported, 1 verified, 0 rejected." in outcome.summary

    findings = build_finding_service(session).list_by_run(run.id)
    dimensions = {finding.dimension for finding in findings}
    assert dimensions == {Dimension.security, Dimension.quality}
    assert any(finding.rule_id == "swallowed-exception" for finding in findings)

    events = {event.stage: event for event in run_service.list_events(run.id, 200)}
    assert events["analyze_security_agent"].data["verified"] == 1
    assert events["analyze_quality_agent"].data["verified"] == 1


def test_quality_failure_keeps_security_and_marks_partial(session: Session, tmp_path) -> None:
    security = FakeReviewer(result=_security_result())
    quality = FakeReviewer(error=RuntimeError("quality provider down"))
    run_service, audit_service, run = _execute(
        session,
        tmp_path,
        security_agent=security,
        quality_agent=quality,
    )

    outcome = audit_service.execute(run)

    assert outcome.status == RunStatus.partial
    assert "Quality agent failed; the remaining results were preserved." in outcome.summary
    assert outcome.prompt_tokens == 100

    findings = build_finding_service(session).list_by_run(run.id)
    assert any(finding.rule_id == "eval-use" for finding in findings)
    assert any(finding.rule_id == "aws_access_key" for finding in findings)
    assert not any(finding.rule_id == "swallowed-exception" for finding in findings)

    events = run_service.list_events(run.id, 200)
    failure = next(event for event in events if event.stage == "analyze_quality_agent")
    assert failure.level == "error"
    assert "quality provider down" in failure.message


def test_security_failure_keeps_quality_and_marks_partial(session: Session, tmp_path) -> None:
    security = FakeReviewer(error=RuntimeError("security provider down"))
    quality = FakeReviewer(result=_quality_result())
    run_service, audit_service, run = _execute(
        session,
        tmp_path,
        security_agent=security,
        quality_agent=quality,
    )

    outcome = audit_service.execute(run)

    assert outcome.status == RunStatus.partial
    assert "Security agent failed; deterministic results were preserved." in outcome.summary
    assert outcome.prompt_tokens == 50

    findings = build_finding_service(session).list_by_run(run.id)
    assert any(finding.rule_id == "swallowed-exception" for finding in findings)
    assert not any(finding.rule_id == "eval-use" for finding in findings)
    assert any(finding.rule_id == "aws_access_key" for finding in findings)


def test_quality_agent_alone_skips_security_without_failing(session: Session, tmp_path) -> None:
    quality = FakeReviewer(result=_quality_result())
    run_service, audit_service, run = _execute(
        session,
        tmp_path,
        security_agent=None,
        quality_agent=quality,
    )

    outcome = audit_service.execute(run)

    assert outcome.status == RunStatus.completed
    assert "Quality agent: 1 reported" in outcome.summary

    events = {event.stage: event for event in run_service.list_events(run.id, 200)}
    assert "skipped" in events["analyze_security_agent"].message


def test_agentless_event_log_stays_at_baseline(session: Session, tmp_path) -> None:
    run_service, audit_service, run = _execute(
        session,
        tmp_path,
        security_agent=None,
        quality_agent=None,
    )

    outcome = audit_service.execute(run)

    assert isinstance(outcome.cost_usd, float)
    stages = [event.stage for event in run_service.list_events(run.id, 500)]
    assert stages == [
        "queued",
        "fetch_snapshot",
        "recon",
        "analyze_security",
        "validate",
        "analyze_security_agent",
        "summarize",
        "finished",
    ]


def test_security_only_run_has_no_quality_event(session: Session, tmp_path) -> None:
    security = FakeReviewer(result=_security_result())
    run_service, audit_service, run = _execute(
        session,
        tmp_path,
        security_agent=security,
        quality_agent=None,
    )

    audit_service.execute(run)

    stages = [event.stage for event in run_service.list_events(run.id, 500)]
    assert "analyze_quality_agent" not in stages
