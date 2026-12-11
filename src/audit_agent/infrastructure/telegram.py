"""Telegram HTTP adapter for completion notifications."""

import httpx

TELEGRAM_MAX_MESSAGE_CHARS = 4096
DEFAULT_API_URL = "https://api.telegram.org"


class TelegramNotifier:
    """Send plain-text messages through the Telegram Bot API.

    The client is created once and reused for every send so connections are
    pooled. Pass ``client`` to inject a preconfigured client in tests.
    """

    def __init__(
        self,
        *,
        bot_token: str,
        chat_id: str,
        api_url: str = DEFAULT_API_URL,
        timeout: float = 10.0,
        client: httpx.Client | None = None,
    ) -> None:
        if not bot_token:
            raise ValueError("bot_token must not be empty")
        if not chat_id:
            raise ValueError("chat_id must not be empty")

        self.bot_token = bot_token
        self.chat_id = chat_id
        self.api_url = api_url.rstrip("/")
        self._client = client if client is not None else httpx.Client(timeout=timeout)

    def send(self, text: str) -> None:
        url = f"{self.api_url}/bot{self.bot_token}/sendMessage"
        payload = {
            "chat_id": self.chat_id,
            "text": text[:TELEGRAM_MAX_MESSAGE_CHARS],
            "disable_web_page_preview": True,
        }
        response = self._client.post(url, json=payload)
        response.raise_for_status()
