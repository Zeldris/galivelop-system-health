"""The time of what is looked at."""

from datetime import datetime, timezone


def now() -> datetime:
    """In UTC."""
    return datetime.now(timezone.utc)
