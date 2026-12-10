"""Run the security slice against a local directory.

This is a development convenience: it uses the same pipeline and scanners as
the worker, but skips GitHub and the queue.

With no argument it generates a temporary fixture with fake credentials, scans
it, prints the findings, and removes it. No secret-like files are committed.

Usage:
    uv run python -m audit_agent.demo [path]
"""

import sys
import tempfile
from pathlib import Path
from uuid import uuid4

from sqlmodel import Session, select

from audit_agent.db import engine, init_db
from audit_agent.findings import SEVERITY_RANK
from audit_agent.models import AuditRun, Finding
from audit_agent.pipeline import SecurityScanPipeline
from audit_agent.snapshot import LocalSnapshotFetcher


def _write_fake_fixture(root: Path) -> None:
    fake_aws_key = "AKIA" + "IOSFODNN7EXAMPLE"
    fake_github_token = "ghp_" + "a" * 36

    (root / "app.py").write_text(
        "# Fake credentials for scanner demonstration.\n"
        f'AWS_ACCESS_KEY_ID = "{fake_aws_key}"\n'
        'password = "SuperSecret12345"\n',
        encoding="utf-8",
    )
    (root / "credentials.env").write_text(
        '# Fake values for scanner demonstration.\nAPI_KEY="a1b2c3d4e5f6g7h8"\n',
        encoding="utf-8",
    )
    (root / "config.js").write_text(
        f'// Fake token for scanner demonstration.\nconst githubToken = "{fake_github_token}";\n',
        encoding="utf-8",
    )
    (root / "README.md").write_text(
        "# Fake vulnerable repository\n\nGenerated at runtime for the local scanner demo.\n",
        encoding="utf-8",
    )


def main() -> None:
    tempdir: tempfile.TemporaryDirectory | None = None
    if len(sys.argv) > 1:
        target = Path(sys.argv[1])
        if not target.is_dir():
            raise SystemExit(f"Directory not found: {target}")
    else:
        tempdir = tempfile.TemporaryDirectory(prefix="audit-demo-")
        target = Path(tempdir.name)
        _write_fake_fixture(target)

    try:
        init_db()

        with Session(engine) as session:
            run = AuditRun(
                repo_full_name="local/demo",
                commit_sha=uuid4().hex,
                ref="local",
            )
            session.add(run)
            session.commit()
            session.refresh(run)

            outcome = SecurityScanPipeline(
                fetcher=LocalSnapshotFetcher(target),
            ).execute(run, session)

            findings = session.exec(select(Finding).where(Finding.run_id == run.id)).all()
            findings.sort(
                key=lambda finding: (
                    SEVERITY_RANK[finding.severity],
                    finding.file_path,
                    finding.line_start,
                )
            )

            print(outcome.summary)
            print()
            for finding in findings:
                print(f"[{finding.severity.value.upper()}] {finding.title}")
                print(f"  {finding.file_path}:{finding.line_start}")
                print(f"  {finding.evidence}")
                print(f"  Fix: {finding.remediation}")
                print()
    finally:
        if tempdir is not None:
            tempdir.cleanup()


if __name__ == "__main__":
    main()
