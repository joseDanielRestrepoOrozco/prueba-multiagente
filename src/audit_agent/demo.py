"""Run the security slice against a local directory.

This is a development convenience: it uses the same services, scanners, and
repositories as the worker, but skips GitHub and the queue. When an OpenAI API
key is configured, the PydanticAI security agent runs too; pass `--no-agent` to
run only the deterministic scanner.

With no path it generates a temporary fixture with fake credentials and a
vulnerable endpoint, scans it, prints the findings, and removes it. No
secret-like files are committed.

Usage:
    uv run python -m audit_agent.demo [path] [--no-agent]
"""

import sys
import tempfile
from pathlib import Path
from uuid import uuid4

from sqlmodel import Session

from audit_agent.composition import (
    build_demo_services,
    build_quality_agent,
    build_security_agent,
    build_testing_agent,
)
from audit_agent.infrastructure.db import engine, init_db
from audit_agent.infrastructure.github import LocalSnapshotFetcher


def _write_fake_fixture(root: Path) -> None:
    fake_aws_key = "AKIA" + "IOSFODNN7EXAMPLE"
    fake_github_token = "ghp_" + "a" * 36

    (root / "app.py").write_text(
        "# Fake credentials and a vulnerable endpoint for the local demo.\n"
        "import json\n"
        "import sqlite3\n\n"
        "from flask import Flask, request\n\n"
        f'AWS_ACCESS_KEY_ID = "{fake_aws_key}"\n'
        'password = "SuperSecret12345"\n\n'
        "app = Flask(__name__)\n\n\n"
        '@app.route("/user")\n'
        "def find_user():\n"
        '    username = request.args.get("username", "")\n'
        '    conn = sqlite3.connect("app.db")\n'
        "    cursor = conn.cursor()\n"
        "    # Vulnerable to SQL injection.\n"
        '    cursor.execute("SELECT * FROM users WHERE name = \'" + username + "\'")\n'
        "    return str(cursor.fetchall())\n\n\n"
        "def load_config(path):\n"
        "    try:\n"
        "        with open(path) as handle:\n"
        "            return json.load(handle)\n"
        "    except Exception:\n"
        "        pass\n",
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
        "# Fake vulnerable repository\n\nGenerated at runtime for the local demo.\n",
        encoding="utf-8",
    )


def main() -> None:
    args = [argument for argument in sys.argv[1:] if argument != "--no-agent"]
    use_agent = "--no-agent" not in sys.argv[1:]

    tempdir: tempfile.TemporaryDirectory | None = None
    if args:
        target = Path(args[0])
        if not target.is_dir():
            raise SystemExit(f"Directory not found: {target}")
    else:
        tempdir = tempfile.TemporaryDirectory(prefix="audit-demo-")
        target = Path(tempdir.name)
        _write_fake_fixture(target)

    try:
        init_db()

        security_agent = build_security_agent() if use_agent else None
        quality_agent = build_quality_agent() if use_agent else None
        testing_agent = build_testing_agent() if use_agent else None

        with Session(engine) as session:
            run_service, audit_service, finding_service = build_demo_services(
                session,
                LocalSnapshotFetcher(target),
                security_agent=security_agent,
                quality_agent=quality_agent,
                testing_agent=testing_agent,
            )
            run, _ = run_service.create_or_get(
                "local/demo",
                uuid4().hex,
                "local",
            )
            outcome = audit_service.execute(run)
            findings = finding_service.list_by_run(run.id)

            print(outcome.summary)
            if any(
                agent is not None
                for agent in (security_agent, quality_agent, testing_agent)
            ):
                print(
                    f"Status: {outcome.status.value} | findings: {outcome.findings_count} | "
                    f"tokens: {outcome.prompt_tokens} in / {outcome.completion_tokens} out | "
                    f"cost: ${outcome.cost_usd:.6f}"
                )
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
