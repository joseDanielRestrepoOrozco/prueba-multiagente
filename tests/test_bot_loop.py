import threading

import pytest
from sqlmodel import Session

from audit_agent.bot import run_bot
from audit_agent.composition import _allowed_chat_ids, build_chat_service
from audit_agent.infrastructure.config import settings


class FakeService:
    def __init__(self) -> None:
        self.calls: list[tuple[int, str, str]] = []

    def handle_text(self, *, update_id: int, chat_id: str, text: str) -> str | None:
        self.calls.append((update_id, chat_id, text))
        return None if text == "silent" else "reply"


class FakeClient:
    def __init__(self) -> None:
        self.offsets: list[int | None] = []
        self.sent: list[tuple[str, str]] = []
        self.fail_first = False
        self._updates: list[list[dict]] = [
            [
                {"update_id": 1, "message": {"text": "hi", "chat": {"id": 42}}},
                {"update_id": 2, "message": {"chat": {"id": 42}}},
                {"update_id": 3, "message": {"text": "silent", "chat": {"id": 42}}},
            ]
        ]

    def get_updates(self, offset: int | None = None, timeout: int = 25) -> list[dict]:
        self.offsets.append(offset)
        if self.fail_first:
            self.fail_first = False
            raise RuntimeError("transport down")
        if not self._updates:
            raise StopIteration
        return self._updates.pop(0)

    def send_message(self, chat_id: str, text: str) -> None:
        self.sent.append((chat_id, text))


def test_run_bot_processes_updates_and_advances_offset() -> None:
    service = FakeService()
    client = FakeClient()
    stop = threading.Event()
    original = client.get_updates

    def get_updates(offset: int | None = None, timeout: int = 25) -> list[dict]:
        try:
            return original(offset, timeout)
        except StopIteration:
            stop.set()
            return []

    client.get_updates = get_updates  # type: ignore[method-assign]

    run_bot(chat_service=service, client=client, stop_event=stop, poll_timeout=0)

    assert service.calls == [(1, "42", "hi"), (3, "42", "silent")]
    assert client.sent == [("42", "reply")]
    assert client.offsets == [None, 4]


def test_run_bot_survives_polling_errors() -> None:
    service = FakeService()
    client = FakeClient()
    client.fail_first = True
    stop = threading.Event()
    first = client.get_updates

    def get_updates(offset: int | None = None, timeout: int = 25) -> list[dict]:
        try:
            return first(offset, timeout)
        except StopIteration:
            stop.set()
            return []

    client.get_updates = get_updates  # type: ignore[method-assign]

    run_bot(
        chat_service=service,
        client=client,
        stop_event=stop,
        poll_timeout=0,
        error_sleep=0.0,
    )

    assert service.calls == [(1, "42", "hi"), (3, "42", "silent")]


def test_allowed_chat_ids_falls_back_to_the_notifier_chat(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "telegram_allowed_chat_ids", "")
    monkeypatch.setattr(settings, "telegram_chat_id", "7")

    assert _allowed_chat_ids() == ("7",)


def test_chat_service_is_disabled_without_an_api_key(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "telegram_bot_token", "token")
    monkeypatch.setattr(settings, "telegram_allowed_chat_ids", "42")
    monkeypatch.setattr(settings, "llm_api_key", "")

    assert build_chat_service(session) is None
