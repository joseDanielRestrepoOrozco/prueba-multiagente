from datetime import datetime, timedelta

import pytest
from sqlmodel import Session

from audit_agent.domain.enums import RunStatus
from audit_agent.domain.time import utcnow
from audit_agent.domain.usage import UsageTotals
from audit_agent.infrastructure.models import AuditRunModel
from audit_agent.infrastructure.repositories.usage import SqlUsageRepository
from audit_agent.services.usage_service import UsageService


class FakeChatUsage:
    def __init__(self, prompt: int = 0, completion: int = 0, cost: float = 0.0) -> None:
        self.prompt = prompt
        self.completion = completion
        self.cost = cost
        self.since: datetime | None = None

    def cost_since(self, since: datetime) -> tuple[int, int, float]:
        self.since = since
        return self.prompt, self.completion, self.cost


def _run(
    session: Session,
    *,
    status: RunStatus = RunStatus.completed,
    cost: float = 0.0,
    created_at: datetime | None = None,
    findings: int = 0,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    suffix: str = "0",
) -> AuditRunModel:
    model = AuditRunModel(
        id=f"run-{suffix}",
        repo_full_name="acme/demo",
        commit_sha=f"{suffix:0>40}"[:40],
        status=status,
        created_at=created_at or utcnow(),
        findings_count=findings,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cost_usd=cost,
    )
    session.add(model)
    session.commit()
    return model


def test_empty_window_returns_zeros(session: Session) -> None:
    service = UsageService(SqlUsageRepository(session))

    report = service.report(days=30, volumes=(100,))

    assert report.audit == UsageTotals(
        runs=0,
        completed=0,
        failed=0,
        partial=0,
        findings=0,
        prompt_tokens=0,
        completion_tokens=0,
        cost_usd=0.0,
    )
    assert report.cost_per_run_usd == 0.0
    assert report.projections[0].projected_audit_cost_usd == 0.0
    assert report.projected_chat_cost_usd == 0.0


def test_window_aggregates_statuses_findings_and_cost(session: Session) -> None:
    _run(session, cost=0.10, findings=3, prompt_tokens=1000, completion_tokens=100, suffix="1")
    _run(session, cost=0.20, findings=2, prompt_tokens=2000, completion_tokens=200, suffix="2")
    _run(
        session,
        status=RunStatus.failed,
        cost=0.0,
        findings=0,
        suffix="3",
    )
    service = UsageService(SqlUsageRepository(session))

    report = service.report(days=30)

    assert report.audit.runs == 3
    assert report.audit.completed == 2
    assert report.audit.failed == 1
    assert report.audit.partial == 0
    assert report.audit.findings == 5
    assert report.audit.prompt_tokens == 3000
    assert report.audit.completion_tokens == 300
    assert report.audit.cost_usd == pytest.approx(0.30)
    assert report.cost_per_run_usd == pytest.approx(0.1)


def test_runs_outside_the_window_are_excluded(session: Session) -> None:
    old = utcnow() - timedelta(days=45)
    _run(session, cost=5.0, created_at=old, suffix="old")
    _run(session, cost=0.5, suffix="new")
    service = UsageService(SqlUsageRepository(session))

    report = service.report(days=30)

    assert report.audit.runs == 1
    assert report.audit.cost_usd == pytest.approx(0.5)


def test_projections_preserve_volume_order_and_use_average_cost(session: Session) -> None:
    _run(session, cost=0.25, suffix="1")
    _run(session, cost=0.75, suffix="2")
    service = UsageService(SqlUsageRepository(session))

    report = service.report(days=30, volumes=(5000, 100))

    assert [item.runs_per_month for item in report.projections] == [5000, 100]
    assert report.projections[0].projected_audit_cost_usd == pytest.approx(2500.0)
    assert report.projections[1].projected_audit_cost_usd == pytest.approx(50.0)


def test_chat_cost_is_reported_and_scaled_to_thirty_days(session: Session) -> None:
    _run(session, cost=0.1, suffix="1")
    chats = FakeChatUsage(prompt=400, completion=100, cost=0.02)
    service = UsageService(SqlUsageRepository(session), chats=chats)

    report = service.report(days=10)

    assert chats.since is not None
    assert report.chat_prompt_tokens == 400
    assert report.chat_completion_tokens == 100
    assert report.chat_cost_usd == pytest.approx(0.02)
    assert report.projected_chat_cost_usd == pytest.approx(0.06)


def test_invalid_parameters_raise_value_error(session: Session) -> None:
    service = UsageService(SqlUsageRepository(session))

    with pytest.raises(ValueError):
        service.report(days=0)
    with pytest.raises(ValueError):
        service.report(days=30, runs_per_month=0)
    with pytest.raises(ValueError):
        service.report(days=30, volumes=(100, 0))
