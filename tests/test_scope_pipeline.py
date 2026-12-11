from sqlmodel import Session, select

from audit_agent.composition import (
    build_audit_service,
    build_finding_service,
    build_run_service,
)
from audit_agent.infrastructure.github import LocalSnapshotFetcher
from audit_agent.infrastructure.models import RunScopeModel

AWS_EXAMPLE_KEY = "AKIA" + "IOSFODNN7EXAMPLE"
GITHUB_TOKEN = "ghp_" + "a" * 36


def _write_repo(root) -> None:
    (root / "a.py").write_text(
        f'AWS_ACCESS_KEY_ID = "{AWS_EXAMPLE_KEY}"\n',
        encoding="utf-8",
    )
    (root / "b.py").write_text(
        f'github_token = "{GITHUB_TOKEN}"\n',
        encoding="utf-8",
    )
    (root / "README.md").write_text("# Demo\n", encoding="utf-8")


def _execute(session: Session, tmp_path, paths: list[str]):
    _write_repo(tmp_path)
    run_service = build_run_service(session)
    audit_service = build_audit_service(
        session,
        fetcher=LocalSnapshotFetcher(tmp_path),
    )
    run, _ = run_service.create_or_get(
        "acme/demo",
        "s" * 40,
        "refs/heads/agent-audit",
        paths,
    )
    outcome = audit_service.execute(run)
    return run_service, run, outcome


def test_scope_limits_inventory_and_findings(session: Session, tmp_path) -> None:
    run_service, run, outcome = _execute(session, tmp_path, ["a.py"])

    findings = build_finding_service(session).list_by_run(run.id)
    assert outcome.findings_count == 1
    assert [finding.file_path for finding in findings] == ["a.py"]
    assert findings[0].rule_id == "aws_access_key"
    assert "Scoped to 1 changed path(s)." in outcome.summary

    events = {event.stage: event for event in run_service.list_events(run.id, 200)}
    assert events["recon"].data["scope_paths"] == 1
    assert events["recon"].data["scope_missing"] == 0
    assert events["recon"].data["files_scanned"] == 1


def test_scope_ignores_missing_paths_and_counts_them(session: Session, tmp_path) -> None:
    run_service, run, outcome = _execute(session, tmp_path, ["a.py", "gone.py"])

    findings = build_finding_service(session).list_by_run(run.id)
    assert outcome.findings_count == 1
    assert [finding.file_path for finding in findings] == ["a.py"]
    assert "Scoped to 2 changed path(s)." in outcome.summary

    events = {event.stage: event for event in run_service.list_events(run.id, 200)}
    assert events["recon"].data["scope_paths"] == 2
    assert events["recon"].data["scope_missing"] == 1


def test_no_scope_scans_every_file(session: Session, tmp_path) -> None:
    _, run, outcome = _execute(session, tmp_path, [])

    findings = build_finding_service(session).list_by_run(run.id)
    assert {finding.rule_id for finding in findings} == {"aws_access_key", "github_token"}
    assert "Scoped to" not in outcome.summary


def test_api_persists_scope(client, session: Session) -> None:
    response = client.post(
        "/api/v1/runs",
        json={
            "repo_full_name": "acme/demo",
            "commit_sha": "1" * 40,
            "paths": ["src\\app.py", "src//app.py", "docs/readme.md"],
        },
    )

    assert response.status_code == 202
    run_id = response.json()["id"]
    scope = session.exec(
        select(RunScopeModel).where(RunScopeModel.run_id == run_id)
    ).first()
    assert scope is not None
    assert scope.paths_json == '["src/app.py","docs/readme.md"]'


def test_api_keeps_the_first_scope_on_idempotent_replay(client, session: Session) -> None:
    sha = "2" * 40
    first = client.post(
        "/api/v1/runs",
        json={"repo_full_name": "acme/demo", "commit_sha": sha, "paths": ["a.py"]},
    )
    second = client.post(
        "/api/v1/runs",
        json={"repo_full_name": "acme/demo", "commit_sha": sha, "paths": ["b.py"]},
    )

    assert first.status_code == 202
    assert second.status_code == 200
    run_id = first.json()["id"]
    scope = session.exec(
        select(RunScopeModel).where(RunScopeModel.run_id == run_id)
    ).first()
    assert scope is not None
    assert scope.paths_json == '["a.py"]'


def test_api_rejects_invalid_paths(client) -> None:
    base = {"repo_full_name": "acme/demo", "commit_sha": "3" * 40}
    for paths in (["../secrets"], ["/etc/passwd"], [f"f{i}.py" for i in range(201)]):
        response = client.post("/api/v1/runs", json={**base, "paths": paths})
        assert response.status_code == 422, paths
