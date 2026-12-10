import io
import tarfile

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from audit_agent.findings import save_findings
from audit_agent.inventory import build_inventory
from audit_agent.models import AuditRun, Finding, RunEvent, RunStatus
from audit_agent.pipeline import SecurityScanPipeline
from audit_agent.redaction import redact_secrets
from audit_agent.scanners.secrets import scan_secrets
from audit_agent.snapshot import (
    LocalSnapshotFetcher,
    SnapshotError,
    extract_tarball,
)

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

    drafts = scan_secrets(inventory)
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


def test_save_findings_persists_and_deduplicates(session: Session, tmp_path) -> None:
    _write_repo(tmp_path)
    inventory = build_inventory(tmp_path)
    drafts = scan_secrets(inventory)

    run = AuditRun(repo_full_name="acme/demo", commit_sha="a" * 40)
    session.add(run)
    session.commit()
    session.refresh(run)

    saved = save_findings(session, run, drafts, inventory)
    findings = session.exec(select(Finding).where(Finding.run_id == run.id)).all()

    assert saved == len(drafts)
    assert len(findings) == saved
    assert run.findings_count == saved

    assert save_findings(session, run, drafts, inventory) == 0


def test_security_pipeline_completes_and_persists(
    session: Session,
    tmp_path,
) -> None:
    _write_repo(tmp_path)
    run = AuditRun(repo_full_name="acme/demo", commit_sha="b" * 40)
    session.add(run)
    session.commit()
    session.refresh(run)

    pipeline = SecurityScanPipeline(fetcher=LocalSnapshotFetcher(tmp_path))
    outcome = pipeline.execute(run, session)

    assert outcome.status == RunStatus.completed
    assert outcome.findings_count >= 3

    findings = session.exec(select(Finding).where(Finding.run_id == run.id)).all()
    assert len(findings) == outcome.findings_count

    events = session.exec(select(RunEvent).where(RunEvent.run_id == run.id)).all()
    stages = {event.stage for event in events}
    assert {
        "fetch_snapshot",
        "recon",
        "analyze_security",
        "validate",
        "summarize",
    } <= stages


def test_findings_api_lists_and_filters(
    client: TestClient,
    session: Session,
    tmp_path,
) -> None:
    _write_repo(tmp_path)
    run = AuditRun(repo_full_name="acme/demo", commit_sha="c" * 40)
    session.add(run)
    session.commit()
    session.refresh(run)

    SecurityScanPipeline(fetcher=LocalSnapshotFetcher(tmp_path)).execute(run, session)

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
