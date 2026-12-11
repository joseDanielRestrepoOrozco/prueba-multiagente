from dataclasses import dataclass, field

from sqlmodel import Session

from audit_agent.composition import (
    build_audit_service,
    build_finding_service,
    build_run_service,
)
from audit_agent.infrastructure.github import LocalSnapshotFetcher

AWS_EXAMPLE_KEY = "AKIA" + "IOSFODNN7EXAMPLE"


@dataclass(slots=True)
class FakeNotifier:
    texts: list[str] = field(default_factory=list)
    error: Exception | None = None

    def send(self, text: str) -> None:
        if self.error is not None:
            raise self.error
        self.texts.append(text)


def _write_repo(root) -> None:
    (root / "app.py").write_text(
        f'AWS_ACCESS_KEY_ID = "{AWS_EXAMPLE_KEY}"\n',
        encoding="utf-8",
    )
    (root / "README.md").write_text("# Demo\n", encoding="utf-8")


def _execute(session: Session, tmp_path, notifier):
    _write_repo(tmp_path)
    run_service = build_run_service(session)
    audit_service = build_audit_service(
        session,
        fetcher=LocalSnapshotFetcher(tmp_path),
        notifier=notifier,
    )
    run, _ = run_service.create_or_get(
        "acme/demo",
        "n" * 40,
        "refs/heads/agent-audit",
    )
    outcome = audit_service.execute(run)
    return run_service, run, outcome


def test_completion_message_is_sent_with_metadata_only(
    session: Session,
    tmp_path,
) -> None:
    notifier = FakeNotifier()
    run_service, run, outcome = _execute(session, tmp_path, notifier)

    assert outcome.status.value == "completed"
    assert len(notifier.texts) == 1
    text = notifier.texts[0]
    assert text.startswith("COMPLETED — acme/demo@")
    assert "Findings: 1 (critical: 1, high: 0, medium: 0, low: 0)" in text
    assert "[critical] AWS access key committed to the repository" in text
    assert "app.py:1" in text
    assert "Cost: $" in text
    assert AWS_EXAMPLE_KEY not in text
    assert len(text) <= 3900

    events = {event.stage: event for event in run_service.list_events(run.id, 200)}
    assert events["notify"].level == "info"
    assert events["notify"].message == "Completion notification sent"


def test_notification_failure_does_not_change_the_run(session: Session, tmp_path) -> None:
    notifier = FakeNotifier(error=RuntimeError("telegram down"))
    run_service, run, outcome = _execute(session, tmp_path, notifier)

    assert outcome.status.value == "completed"
    findings = build_finding_service(session).list_by_run(run.id)
    assert len(findings) == 1

    events = {event.stage: event for event in run_service.list_events(run.id, 200)}
    assert events["notify"].level == "error"
    assert "Notification failed: RuntimeError" in events["notify"].message


def test_no_notifier_keeps_the_baseline_event_list(session: Session, tmp_path) -> None:
    run_service, run, outcome = _execute(session, tmp_path, None)

    assert outcome.status.value == "completed"
    stages = [event.stage for event in run_service.list_events(run.id, 200)]
    assert "notify" not in stages
    assert stages[-1] == "finished"
