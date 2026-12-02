"""Time helpers. All timestamps are stored and compared in UTC."""

from datetime import UTC, datetime


def utcnow() -> datetime:
    return datetime.now(UTC)


def as_utc(dt: datetime) -> datetime:
    """Treat naive datetimes (e.g. read back from SQLite) as UTC."""
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def minutes_waited(arrived_at: datetime, now: datetime | None = None) -> int:
    """Whole minutes elapsed since arrival, never negative."""
    now = as_utc(now or utcnow())
    seconds = (now - as_utc(arrived_at)).total_seconds()
    return max(0, int(seconds // 60))
