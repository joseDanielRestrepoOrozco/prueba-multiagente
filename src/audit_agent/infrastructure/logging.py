import logging

from audit_agent.infrastructure.config import settings


def configure_logging() -> None:
    """Configure process logging without leaking credentials.

    ``httpx`` logs every request URL at INFO and the Telegram Bot API URL
    embeds the bot token, so those loggers stay at WARNING everywhere.
    """

    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
