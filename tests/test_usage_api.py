from fastapi.testclient import TestClient
from sqlmodel import Session

from audit_agent.domain.enums import RunStatus
from audit_agent.domain.time import utcnow
from audit_agent.infrastructure.models import AuditRunModel


def _run(
    session: Session,
    suffix: str,
    cost: float,
    status: RunStatus = RunStatus.completed,
) -> None:
    session.add(
        AuditRunModel(
            id=f"run-{suffix}",
            repo_full_name="acme/demo",
            commit_sha=f"{suffix:0>40}"[:40],
            status=status,
            created_at=utcnow(),
            findings_count=2,
            prompt_tokens=100,
            completion_tokens=10,
            cost_usd=cost,
        )
    )
    session.commit()


def test_usage_endpoint_aggregates_and_projects(client: TestClient, session: Session) -> None:
    _run(session, "1", 0.10)
    _run(session, "2", 0.30)
    _run(session, "3", 0.0, status=RunStatus.failed)

    response = client.get("/api/v1/usage", params={"days": 30, "runs_per_month": 1000})

    assert response.status_code == 200
    body = response.json()
    assert body["window_days"] == 30
    assert body["audit"]["runs"] == 3
    assert body["audit"]["completed"] == 2
    assert body["audit"]["failed"] == 1
    assert body["audit"]["findings"] == 6
    assert body["audit"]["cost_usd"] == 0.4
    assert body["chat"]["cost_usd"] == 0.0
    assert body["cost_per_run_usd"] == round(0.4 / 3, 6)
    assert [item["runs_per_month"] for item in body["projections"]] == [100, 500, 1000, 5000]
    assert body["projections"][2]["projected_audit_cost_usd"] == round(1000 * 0.4 / 3, 6)
    assert body["projected_chat_cost_usd"] == 0.0


def test_usage_endpoint_defaults_to_thirty_days(client: TestClient) -> None:
    response = client.get("/api/v1/usage")

    assert response.status_code == 200
    assert response.json()["window_days"] == 30
    assert response.json()["audit"]["runs"] == 0


def test_usage_endpoint_rejects_invalid_parameters(client: TestClient) -> None:
    assert client.get("/api/v1/usage", params={"days": 0}).status_code == 422
    assert client.get("/api/v1/usage", params={"runs_per_month": 0}).status_code == 422
