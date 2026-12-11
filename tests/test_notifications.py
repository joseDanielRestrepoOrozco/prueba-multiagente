import json

import httpx
import pytest

from audit_agent.domain.entities import AuditRun, Finding
from audit_agent.domain.enums import Dimension, RunStatus, Severity
from audit_agent.domain.notifications import (
    MAX_MESSAGE_CHARS,
    build_completion_message,
)
from audit_agent.domain.outcomes import RunOutcome
from audit_agent.infrastructure.telegram import TelegramNotifier

EVIDENCE_MARKER = "SHOULD_NOT_LEAK_EVIDENCE"
COMMIT_SHA = "abcdef1234567890abcdef1234567890abcdef12"


def _run() -> AuditRun:
    return AuditRun.new("acme/demo", COMMIT_SHA, "refs/heads/agent-audit", 3)


def _outcome(
    *,
    status: RunStatus = RunStatus.completed,
    summary: str = "Audit finished cleanly.",
    findings_count: int = 0,
) -> RunOutcome:
    return RunOutcome(
        status=status,
        summary=summary,
        findings_count=findings_count,
        prompt_tokens=1000,
        completion_tokens=200,
        cost_usd=0.001234,
    )


def _finding(
    severity: Severity,
    title: str,
    *,
    path: str = "src/app.py",
    line: int = 10,
) -> Finding:
    return Finding.new(
        run_id="run-1",
        dimension=Dimension.security,
        severity=severity,
        rule_id=None,
        title=title,
        file_path=path,
        line_start=line,
        line_end=None,
        evidence=EVIDENCE_MARKER,
        root_cause="root cause details",
        impact="impact details",
        remediation="remediation details",
        confidence=0.9,
        evidence_verified=True,
        fingerprint=f"fp-{title}",
    )


def test_message_contains_status_repo_sha_summary_counts_and_cost() -> None:
    findings = [
        _finding(Severity.medium, "Medium issue", path="b.py", line=20),
        _finding(Severity.critical, "Critical issue", path="a.py", line=5),
        _finding(Severity.high, "High issue", path="c.py", line=30),
    ]

    text = build_completion_message(_run(), findings, _outcome(findings_count=3))

    assert "COMPLETED" in text
    assert "acme/demo" in text
    assert COMMIT_SHA[:7] in text
    assert "Audit finished cleanly." in text
    assert "Findings: 3 (critical: 1, high: 1, medium: 1, low: 0)" in text
    assert "Cost: $0.001234 | tokens: 1000 in / 200 out" in text


def test_message_renders_summary_verbatim_including_partial_notes() -> None:
    summary = "Partial run: one agent failed.\nSecurity review completed."

    text = build_completion_message(
        _run(),
        [],
        _outcome(status=RunStatus.partial, summary=summary),
    )

    assert summary in text
    assert "PARTIAL" in text


def test_message_never_includes_evidence() -> None:
    findings = [_finding(Severity.high, "Leaky finding")]

    text = build_completion_message(_run(), findings, _outcome(findings_count=1))

    assert EVIDENCE_MARKER not in text
    assert "root cause details" not in text
    assert "remediation details" not in text


def test_message_sorts_findings_by_severity_then_path_and_line() -> None:
    findings = [
        _finding(Severity.medium, "Medium", path="a.py", line=1),
        _finding(Severity.high, "High second", path="b.py", line=2),
        _finding(Severity.high, "High first", path="a.py", line=9),
        _finding(Severity.critical, "Critical", path="z.py", line=1),
    ]

    text = build_completion_message(_run(), findings, _outcome(findings_count=4))

    expected_order = [
        "- [critical] Critical — z.py:1",
        "- [high] High first — a.py:9",
        "- [high] High second — b.py:2",
        "- [medium] Medium — a.py:1",
    ]
    positions = [text.index(line) for line in expected_order]
    assert positions == sorted(positions)


def test_message_limits_listed_findings_to_eight_but_counts_everything() -> None:
    findings = [
        _finding(Severity.low, f"Low {index}", path=f"module_{index}.py", line=index + 1)
        for index in range(10)
    ]

    text = build_completion_message(_run(), findings, _outcome(findings_count=10))

    assert text.count("- [low]") == 8
    assert "Findings: 10" in text
    assert "module_8.py" not in text
    assert "module_9.py" not in text


def test_message_truncates_at_a_line_boundary_below_the_limit() -> None:
    findings = [_finding(Severity.high, "x" * 5000, path="big.py", line=1)]

    text = build_completion_message(_run(), findings, _outcome(findings_count=1))

    assert len(text) <= MAX_MESSAGE_CHARS
    assert text.endswith("… (truncated)")
    assert "\n… (truncated)" in text
    assert "COMPLETED" in text


def test_notifier_posts_expected_request_and_reuses_the_client() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"ok": True})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    notifier = TelegramNotifier(bot_token="123:abc", chat_id="42", client=client)

    notifier.send("hello")
    notifier.send("hello again")

    assert len(requests) == 2
    request = requests[0]
    assert request.method == "POST"
    assert str(request.url) == "https://api.telegram.org/bot123:abc/sendMessage"
    assert json.loads(request.content) == {
        "chat_id": "42",
        "text": "hello",
        "disable_web_page_preview": True,
    }


def test_notifier_uses_custom_api_url_and_caps_message_length() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"ok": True})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    notifier = TelegramNotifier(
        bot_token="token",
        chat_id="7",
        api_url="https://tg.example/",
        client=client,
    )

    notifier.send("y" * 5000)

    assert str(requests[0].url) == "https://tg.example/bottoken/sendMessage"
    payload = json.loads(requests[0].content)
    assert len(payload["text"]) == 4096
    assert payload["text"] == "y" * 4096


def test_notifier_raises_http_status_error_on_failure() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"ok": False})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    notifier = TelegramNotifier(bot_token="token", chat_id="7", client=client)

    with pytest.raises(httpx.HTTPStatusError):
        notifier.send("hello")


@pytest.mark.parametrize(
    ("bot_token", "chat_id"),
    [("", "42"), ("token", "")],
)
def test_notifier_rejects_empty_credentials(bot_token: str, chat_id: str) -> None:
    with pytest.raises(ValueError):
        TelegramNotifier(bot_token=bot_token, chat_id=chat_id)
