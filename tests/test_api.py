import hashlib
import hmac
import json

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from audit_agent.infrastructure.config import settings
from audit_agent.infrastructure.models import AuditRunModel


def _payload(sha: str = "a" * 40, repo: str = "acme/demo") -> dict[str, str]:
    return {
        "repo_full_name": repo,
        "commit_sha": sha,
        "ref": "refs/heads/agent-audit",
    }


def test_health(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_create_run_is_idempotent(
    client: TestClient,
    session: Session,
) -> None:
    first = client.post("/api/v1/runs", json=_payload())
    second = client.post("/api/v1/runs", json=_payload())

    assert first.status_code == 202
    assert first.json()["status"] == "queued"
    assert first.headers["location"].startswith("/api/v1/runs/")

    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]

    runs = session.exec(select(AuditRunModel)).all()
    assert len(runs) == 1


def test_create_run_rejects_invalid_payload(client: TestClient) -> None:
    response = client.post(
        "/api/v1/runs",
        json=_payload(repo="not-a-repo"),
    )

    assert response.status_code == 422


def test_get_run_returns_not_found(client: TestClient) -> None:
    response = client.get("/api/v1/runs/does-not-exist")

    assert response.status_code == 404


def test_create_run_records_queued_event(client: TestClient) -> None:
    created = client.post("/api/v1/runs", json=_payload(sha="b" * 40))

    response = client.get(f"/api/v1/runs/{created.json()['id']}/events")

    assert response.status_code == 200
    events = response.json()
    assert len(events) == 1
    assert events[0]["stage"] == "queued"


def test_signature_is_enforced_when_secret_is_set(
    client: TestClient,
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "webhook_secret", "top-secret")
    payload = _payload(sha="c" * 40)
    body = json.dumps(payload).encode("utf-8")

    unsigned = client.post(
        "/api/v1/runs",
        content=body,
        headers={"Content-Type": "application/json"},
    )
    assert unsigned.status_code == 401

    signature = (
        "sha256="
        + hmac.new(
            b"top-secret",
            body,
            hashlib.sha256,
        ).hexdigest()
    )
    signed = client.post(
        "/api/v1/runs",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Audit-Signature": signature,
        },
    )
    assert signed.status_code == 202
