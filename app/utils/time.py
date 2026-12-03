"""Timestamp formatting."""
from datetime import datetime, timezone


def iso(value: datetime | None) -> str | None:
    """Formats a datetime like JavaScript's toISOString (UTC, milliseconds, trailing Z)."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
