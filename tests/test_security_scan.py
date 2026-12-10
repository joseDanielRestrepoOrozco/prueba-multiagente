import io
import tarfile

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from audit_agent.composition import (
    build_demo_services,
    build_finding_service,
    build_run_service,
)
from audit_agent.domain.enums import RunStatus
from audit_agent.infrastructure.github import (
    LocalSnapshotFetcher,
    SnapshotError,
    extract_tarball,
)
from audit_agent.infrastructure.inventory import FileTextReader, build_inventory
from audit_agent.infrastructure.redaction import redact_secrets
from audit_agent.infrastructure.scanners.secrets import scan_secrets

AWS_EXAMPLE_KEY = "AKIA" + "IOSFODNN7EXAMPLE"
GENERIC_PASSWORD = "SuperSecret12345"
GENERIC_API_KEY = "a1b2c3d4e5f6g7h8"
GITHUB_TOKEN = "ghp_" + "a" * 36


def _write_repo(root) -> None:
    (root / "app.py").write_text(
        f'AWS_ACCESS_KEY_ID = "{AWS_EXAMPLE_KEY}"\npassword = "{GENERIC_PASSWORD}"\n',
        encoding="utf-8",
    )
    (root / ".env").write_text(
        f'API_KEY="{GENERIC_API_KEY}"\n',
        encoding="utf-8",
    )
    (root / "config.js").write_text(
        f'const githubToken = "{GITHUB_TOKEN}";\n',
        encoding="utf-8",
    )
    (root / "node_modules").mkdir()
    (root / "node_modules" / "bad.js").write_text(
        f'const token = "{GITHUB_TOKEN}";\n',
        encoding="utf-8",
    )
    (root / "image.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00")
    (root / "README.md").write_text("# Demo repository\n", encoding="utf-8")


def test_inventory_skips_vendor_and_binary_files(tmp_path) -> None:
    _write_repo(tmp_path)

    inventory = build_inventory(tmp_path)
    paths = {snapshot_file.path for snapshot_file in inventory.files}

    assert "app.py" in paths
    assert ".env" in paths
    assert "README.md" in paths
    assert not any(path.startswith("node_modules/") for path in paths)
    assert "image.png" not in paths


def test_secret_scanner_finds_and_redacts(tmp_path) -> None:
    _write_repo(tmp_path)
    inventory = build_inventory(tmp_path)
    reader = FileTextReader(tmp_path, max_file_bytes=200_000)

    drafts = scan_secrets(inventory, reader)
    rules = {draft.rule_id for draft in drafts}

    assert "aws_access_key" in rules
    assert "generic_credential" in rules
    assert len(drafts) >= 3
    for draft in drafts:
        assert draft.evidence_verified is True
        assert AWS_EXAMPLE_KEY not in draft.evidence
        assert GENERIC_PASSWORD not in draft.evidence
        assert GENERIC_API_KEY not in draft.evidence


def test_redact_secrets_removes_provider_tokens() -> None:
    text = f'token = "{GITHUB_TOKEN}"'

    redacted = redact_secrets(text)

    assert GITHUB_TOKEN not in redacted
    assert "[REDACTED:github_token]" in redacted


def test_save_findings_persists_and_deduplicates(
    session: Session,
    tmp_path,
) -> None:
    _write_repo(tmp_path)
    inventory = build_inventory(tmp_path)
    reader = FileTextReader(tmp_path, max_file_bytes=200_000)
    drafts = scan_secrets(inventory, reader)

    run_service = build_run_service(session)
    run, _ = run_service.create_or_get(
        "acme/demo",
        "a" * 40,
        "refs/heads/agent-audit",
    )
    finding_service = build_finding_service(session)

    saved = finding_service.save_validated(run.id, drafts, reader)
    findings = finding_service.list_by_run(run.id)

    assert len(saved) == len(drafts)
    assert len(findings) == len(saved)
    assert finding_service.save_validated(run.id, drafts, reader) == []


def test_security_pipeline_completes_and_persists(
    session: Session,
    tmp_path,
) -> None:
    _write_repo(tmp_path)
    run_service, audit_service, finding_service = build_demo_services(
        session,
        LocalSnapshotFetcher(tmp_path),
    )
    run, _ = run_service.create_or_get(
        "acme/demo",
        "b" * 40,
        "refs/heads/agent-audit",
    )

    outcome = audit_service.execute(run)

    assert outcome.status == RunStatus.completed
    assert outcome.findings_count >= 3

    findings = finding_service.list_by_run(run.id)
    assert len(findings) == outcome.findings_count

    reloaded = run_service.get(run.id)
    assert reloaded.findings_count == outcome.findings_count

    events = run_service.list_events(run.id, 200)
    stages = {event.stage for event in events}
    assert {
        "fetch_snapshot",
        "recon",
        "analyze_security",
        "validate",
        "summarize",
    } <= stages


class FailingFetcher:
    def fetch(self, repo_full_name: str, commit_sha: str):  # noqa: ANN201
        raise SnapshotError("boom")


def test_audit_service_requeues_on_failure(session: Session) -> None:
    run_service, audit_service, _ = build_demo_services(
        session,
        FailingFetcher(),  # type: ignore[arg-type]
    )
    run, _ = run_service.create_or_get(
        "acme/demo",
        "d" * 40,
        "refs/heads/agent-audit",
    )

    outcome = audit_service.execute(run)

    assert outcome.status == RunStatus.queued
    reloaded = run_service.get(run.id)
    assert reloaded.status == RunStatus.queued
    assert reloaded.last_error is not None
    assert "boom" in reloaded.last_error


def test_findings_api_lists_and_filters(
    client: TestClient,
    session: Session,
    tmp_path,
) -> None:
    _write_repo(tmp_path)
    run_service, audit_service, _ = build_demo_services(
        session,
        LocalSnapshotFetcher(tmp_path),
    )
    run, _ = run_service.create_or_get(
        "acme/demo",
        "c" * 40,
        "refs/heads/agent-audit",
    )
    audit_service.execute(run)

    response = client.get(f"/api/v1/runs/{run.id}/findings")
    assert response.status_code == 200
    body = response.json()
    assert len(body) >= 3
    assert {finding["severity"] for finding in body} >= {"critical", "high"}

    filtered = client.get(f"/api/v1/runs/{run.id}/findings?severity=critical")
    assert filtered.status_code == 200
    assert all(finding["severity"] == "critical" for finding in filtered.json())


def test_extract_tarball_rejects_path_traversal(tmp_path) -> None:
    archive_path = tmp_path / "bad.tar.gz"
    with tarfile.open(archive_path, "w:gz") as archive:
        info = tarfile.TarInfo("../evil.txt")
        info.size = 1
        archive.addfile(info, io.BytesIO(b"x"))

    with pytest.raises(SnapshotError):
        extract_tarball(archive_path, tmp_path / "output")

    assert not (tmp_path / "evil.txt").exists()


def test_extract_tarball_keeps_expected_root(tmp_path) -> None:
    archive_path = tmp_path / "good.tar.gz"
    content = b"hello"
    with tarfile.open(archive_path, "w:gz") as archive:
        info = tarfile.TarInfo("owner-repo-sha/README.md")
        info.size = len(content)
        archive.addfile(info, io.BytesIO(content))

    extract_tarball(archive_path, tmp_path / "output")

    extracted = tmp_path / "output" / "owner-repo-sha" / "README.md"
    assert extracted.read_text() == "hello"
