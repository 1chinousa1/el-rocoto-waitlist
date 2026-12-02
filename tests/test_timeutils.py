from datetime import UTC, datetime, timedelta, timezone

from app.timeutils import as_utc, minutes_waited

NOW = datetime(2026, 12, 2, 19, 0, tzinfo=UTC)


def test_minutes_waited_whole_minutes():
    assert minutes_waited(NOW - timedelta(minutes=12, seconds=59), NOW) == 12


def test_minutes_waited_zero_at_arrival():
    assert minutes_waited(NOW, NOW) == 0


def test_minutes_waited_never_negative():
    assert minutes_waited(NOW + timedelta(minutes=5), NOW) == 0


def test_minutes_waited_naive_treated_as_utc():
    naive = (NOW - timedelta(minutes=30)).replace(tzinfo=None)
    assert minutes_waited(naive, NOW) == 30


def test_minutes_waited_other_timezone():
    pacific = timezone(timedelta(hours=-8))
    arrived = (NOW - timedelta(minutes=45)).astimezone(pacific)
    assert minutes_waited(arrived, NOW) == 45


def test_minutes_waited_defaults_to_now():
    assert minutes_waited(datetime.now(UTC) - timedelta(minutes=3)) == 3


def test_as_utc_converts():
    pacific = timezone(timedelta(hours=-8))
    assert as_utc(datetime(2026, 12, 2, 11, 0, tzinfo=pacific)) == NOW
