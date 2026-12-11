import json

import httpx
import pytest

from audit_agent.infrastructure.telegram_updates import TelegramBotClient


def test_get_updates_sends_offset_and_returns_result() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={"ok": True, "result": [{"update_id": 11, "message": {"text": "hi"}}]},
        )

    client = TelegramBotClient(
        bot_token="123:abc",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    updates = client.get_updates(offset=5, timeout=3)

    assert updates == [{"update_id": 11, "message": {"text": "hi"}}]
    assert str(requests[0].url) == "https://api.telegram.org/bot123:abc/getUpdates"
    assert json.loads(requests[0].content) == {"timeout": 3, "offset": 5}


def test_get_updates_omits_offset_when_none() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"ok": True, "result": []})

    client = TelegramBotClient(
        bot_token="t",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    assert client.get_updates(timeout=1) == []
    assert json.loads(requests[0].content) == {"timeout": 1}


def test_send_message_posts_chat_and_caps_text() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"ok": True})

    client = TelegramBotClient(
        bot_token="t",
        api_url="https://tg.example/",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    client.send_message("42", "x" * 5000)

    assert str(requests[0].url) == "https://tg.example/bott/sendMessage"
    payload = json.loads(requests[0].content)
    assert payload["chat_id"] == "42"
    assert len(payload["text"]) == 4096


def test_http_failure_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"ok": False})

    client = TelegramBotClient(
        bot_token="t",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    with pytest.raises(httpx.HTTPStatusError):
        client.get_updates()


def test_empty_token_is_rejected() -> None:
    with pytest.raises(ValueError):
        TelegramBotClient(bot_token="")
