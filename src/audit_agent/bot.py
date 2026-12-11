"""Long-polling Telegram bot entrypoint.

The bot is the conversational channel of the audit service: it answers questions
about stored runs and findings. It is optional; without a configured token the
process logs that it is disabled and exits.
"""

import logging
import signal
import threading
import time

from audit_agent.infrastructure.config import settings
from audit_agent.infrastructure.telegram_updates import TelegramBotClient
from audit_agent.services.chat_service import ChatService

logger = logging.getLogger("audit_agent.bot")


def run_bot(
    *,
    chat_service: ChatService,
    client: TelegramBotClient,
    stop_event: threading.Event | None = None,
    poll_timeout: int = 25,
    error_sleep: float = 5.0,
) -> None:
    offset: int | None = None
    while not (stop_event and stop_event.is_set()):
        try:
            updates = client.get_updates(offset, poll_timeout)
        except Exception as exc:  # noqa: BLE001 - the bot must keep polling
            # Transport errors carry the bot token in the URL; log the type only.
            logger.warning("Telegram poll failed (%s)", type(exc).__name__)
            time.sleep(error_sleep)
            continue

        for update in updates:
            update_id = update.get("update_id")
            if not isinstance(update_id, int):
                continue
            offset = max(offset or 0, update_id + 1)

            message = update.get("message") or {}
            text = message.get("text")
            chat = message.get("chat") or {}
            chat_id = chat.get("id")
            if not isinstance(text, str) or chat_id is None:
                continue

            try:
                reply = chat_service.handle_text(
                    update_id=update_id,
                    chat_id=str(chat_id),
                    text=text,
                )
                if reply:
                    client.send_message(str(chat_id), reply)
            except Exception as exc:  # noqa: BLE001 - one update cannot stop the bot
                logger.warning(
                    "Chat handling failed for update %s (%s)",
                    update_id,
                    type(exc).__name__,
                )


def main() -> None:
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    stop_event = threading.Event()

    def _handle_signal(signum, _frame) -> None:
        logger.info("Signal %s received; shutting down", signum)
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    # Imported lazily so importing this module does not require the composition
    # layer (and its optional dependencies) to be importable.
    from sqlmodel import Session

    from audit_agent.composition import build_chat_client, build_chat_service
    from audit_agent.infrastructure.db import engine, init_db

    init_db()
    with Session(engine) as session:
        chat_service = build_chat_service(session)
        client = build_chat_client()
        if chat_service is None or client is None:
            logger.error(
                "Telegram chat is disabled: set AUDIT_TELEGRAM_BOT_TOKEN, an allowed chat id "
                "and an LLM API key to enable it"
            )
            return
        run_bot(
            chat_service=chat_service,
            client=client,
            stop_event=stop_event,
            poll_timeout=settings.telegram_poll_timeout_seconds,
        )


if __name__ == "__main__":
    main()
