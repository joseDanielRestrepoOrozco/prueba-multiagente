import logging

from audit_agent.infrastructure.logging import configure_logging


def test_http_clients_do_not_log_urls_with_credentials() -> None:
    configure_logging()

    assert logging.getLogger("httpx").level == logging.WARNING
    assert logging.getLogger("httpcore").level == logging.WARNING
