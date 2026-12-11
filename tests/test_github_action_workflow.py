"""Regression tests for the signed GitHub Action trigger (S1-S7)."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml
from fastapi import HTTPException

from audit_agent.api.security import verify_signature

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "agent-audit.yml"
SHA = "0123456789abcdef0123456789abcdef01234567"
SECRET = "test-secret"
PAYLOAD = {
    "id": "run-1",
    "status": "queued",
    "repo_full_name": "acme/demo",
    "commit_sha": SHA,
    "ref": "refs/heads/agent-audit",
}


def workflow() -> dict:
    with WORKFLOW.open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def steps() -> list[dict]:
    return workflow()["jobs"]["trigger-audit"]["steps"]


def scripts(tmp_path: Path) -> tuple[Path, Path]:
    check = tmp_path / "check.sh"
    send = tmp_path / "send.sh"
    check.write_text(steps()[0]["run"], encoding="utf-8")
    send.write_text(steps()[1]["run"], encoding="utf-8")
    return check, send


def run_step(script: Path, tmp_path: Path, **env: str) -> subprocess.CompletedProcess:
    base = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "TMPDIR": str(tmp_path),
        "GITHUB_OUTPUT": str(tmp_path / "output.txt"),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md"),
    }
    base.update(env)
    return subprocess.run(
        ["bash", str(script)],
        cwd=tmp_path,
        env=base,
        capture_output=True,
        text=True,
        timeout=60,
    )


class MockApi:
    """Serve canned responses and record the raw body plus signature."""

    def __init__(self, responses: list[tuple[int, dict]]) -> None:
        self.responses = list(responses)
        self.requests: list[tuple[bytes, str]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length)
                outer.requests.append(
                    (body, self.headers.get("X-Audit-Signature", ""))
                )
                status, payload = (
                    outer.responses.pop(0)
                    if len(outer.responses) > 1
                    else outer.responses[0]
                )
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args: object) -> None:
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self) -> MockApi:
        self.thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)

    @property
    def url(self) -> str:
        host, port = self.httpd.server_address
        return f"http://{host}:{port}"


def test_workflow_shape_s1_s2_s6() -> None:
    wf = workflow()
    triggers = wf["on"] if "on" in wf else wf[True]  # PyYAML 1.1 parses `on` as True
    assert triggers["push"]["branches"] == ["agent-audit"]
    assert "workflow_dispatch" in triggers
    assert wf["permissions"] == {"contents": "read"}
    assert wf["concurrency"]["group"] == (
        "agent-audit-${{ github.repository }}-${{ github.sha }}"
    )
    job = wf["jobs"]["trigger-audit"]
    assert job["timeout-minutes"] == 5
    assert all("uses" not in step for step in job["steps"])  # no checkout
    send = job["steps"][1]
    assert send["env"]["REPO"] == "${{ github.repository }}"
    assert send["env"]["SHA"] == "${{ github.sha }}"
    assert send["env"]["REF"] == "${{ github.ref }}"
    assert "--retry" in send["run"]
    assert "--retry-connrefused" in send["run"]
    for key in ("repo_full_name", "commit_sha", "ref"):
        assert f'"{key}"' in send["run"]


def test_step_scripts_are_valid_bash(tmp_path: Path) -> None:
    for script in scripts(tmp_path):
        result = subprocess.run(
            ["bash", "-n", str(script)], capture_output=True, text=True
        )
        assert result.returncode == 0, result.stderr


def test_signature_is_over_exact_bytes_s3(tmp_path: Path) -> None:
    _, send = scripts(tmp_path)
    with MockApi([(202, PAYLOAD)]) as api:
        result = run_step(
            send,
            tmp_path,
            API_URL=api.url,
            WEBHOOK_SECRET=SECRET,
            REPO="acme/demo",
            SHA=SHA,
            REF="refs/heads/agent-audit",
        )
    assert result.returncode == 0, result.stdout + result.stderr
    body, signature = api.requests[0]
    assert json.loads(body) == {
        "repo_full_name": "acme/demo",
        "commit_sha": SHA,
        "ref": "refs/heads/agent-audit",
    }
    expected = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    assert signature == expected
    verify_signature(body, signature, SECRET)
    with pytest.raises(HTTPException) as excinfo:
        verify_signature(body + b" ", signature, SECRET)
    assert excinfo.value.status_code == 401


def test_202_and_200_publish_outputs_and_summary_s5(tmp_path: Path) -> None:
    _, send = scripts(tmp_path)
    with MockApi([(202, PAYLOAD), (200, PAYLOAD)]) as api:
        first = run_step(
            send,
            tmp_path,
            API_URL=api.url,
            WEBHOOK_SECRET=SECRET,
            REPO="acme/demo",
            SHA=SHA,
            REF="refs/heads/agent-audit",
        )
        first_output = (tmp_path / "output.txt").read_text(encoding="utf-8")
        first_summary = (tmp_path / "summary.md").read_text(encoding="utf-8")
        second = run_step(
            send,
            tmp_path,
            API_URL=api.url,
            WEBHOOK_SECRET=SECRET,
            REPO="acme/demo",
            SHA=SHA,
            REF="refs/heads/agent-audit",
        )
    assert first.returncode == 0
    assert "run_id=run-1" in first_output
    assert "run_status=queued" in first_output
    assert "HTTP: `202`" in first_summary
    assert second.returncode == 0
    assert "HTTP: `200`" in (tmp_path / "summary.md").read_text(encoding="utf-8")


def test_other_status_fails_s5(tmp_path: Path) -> None:
    _, send = scripts(tmp_path)
    with MockApi([(401, {"detail": "Invalid signature"})]) as api:
        result = run_step(
            send,
            tmp_path,
            API_URL=api.url,
            WEBHOOK_SECRET="wrong-secret",
            REPO="acme/demo",
            SHA=SHA,
            REF="refs/heads/agent-audit",
        )
    assert result.returncode != 0
    assert "401" in result.stdout
    assert not (tmp_path / "output.txt").exists()


@pytest.mark.parametrize(
    ("env", "secret"),
    [
        ({"API_URL": "", "WEBHOOK_SECRET": SECRET}, "AUDIT_API_URL"),
        ({"API_URL": "http://127.0.0.1:1", "WEBHOOK_SECRET": ""}, "AUDIT_WEBHOOK_SECRET"),
    ],
)
def test_missing_config_fails_fast_s4(
    tmp_path: Path, env: dict[str, str], secret: str
) -> None:
    check, _ = scripts(tmp_path)
    result = run_step(check, tmp_path, **env)
    assert result.returncode != 0
    assert f"::error::Missing repository secret {secret}" in result.stdout


def test_readme_documents_the_action_s7() -> None:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    section = text.split("## GitHub Action", 1)[1].split("\n## ", 1)[0]
    assert "AUDIT_API_URL" in section
    assert "AUDIT_WEBHOOK_SECRET" in section
    assert "localhost is not reachable" in section
    assert "must exist on the branch" in section
    assert "does not wait for findings" in section
