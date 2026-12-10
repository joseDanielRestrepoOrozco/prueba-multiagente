from datetime import UTC, datetime


def utcnow() -> datetime:
    """Return a timezone-aware UTC timestamp.

    SQLModel 0.0.50+ uses a UTC-aware datetime type by default and rejects
    naive values on bind.
    """

    return datetime.now(UTC)
