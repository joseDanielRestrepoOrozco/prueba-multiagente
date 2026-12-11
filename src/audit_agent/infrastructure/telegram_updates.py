"""Telegram Bot API adapter for the conversational channel.

The bot token is part of the request URL, so this module never logs the URL or
the response body: only exception types are safe to log.
"""

import httpx

DEFAULT_API_URL = "https://api.telegram.org"
TELEGRAM_MAX_MESSAGE_CHARS = 4096


class TelegramBotClient:
    def __init__(
        self,
        *,
        bot_token: str,
        api_url: str = DEFAULT_API_URL,
        timeout: float = 35.0,
        client: httpx.Client | None = None,
    ) -> None:
        if not bot_token:
            raise ValueError("bot_token must not be empty")
        self.bot_token = bot_token
        self.api_url = api_url.rstrip("/")
        self._client = client if client is not None else httpx.Client(timeout=timeout)

    def get_updates(self, offset: int | None = None, timeout: int = 25) -> list[dict]:
        payload: dict[str, int] = {"timeout": timeout}
        if offset is not None:
            payload["offset"] = offset
        response = self._client.post(f"{self.api_url}/bot{self.bot_token}/getUpdates", json=payload)
        response.raise_for_status()
        data = response.json()
        return list(data.get("result") or [])

    def send_message(self, chat_id: str, text: str) -> None:
        response = self._client.post(
            f"{self.api_url}/bot{self.bot_token}/sendMessage",
            json={
                "chat_id": chat_id,
                "text": text[:TELEGRAM_MAX_MESSAGE_CHARS],
                "disable_web_page_preview": True,
            },
        )
        response.raise_for_status()
