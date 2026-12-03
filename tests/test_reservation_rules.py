"""Unit tests for reservation rules, time handling, and the rate limiter (no HTTP)."""

from datetime import UTC, date, datetime, time, timedelta

import pytest

from app import reservations as r
from app import restaurant
from app.models import Location, ReservationStatus
from app.ratelimit import ReservationLimiters, SlidingWindowLimiter
from tests.conftest import FROZEN_NOW

TODAY = date(2026, 12, 2)  # Wednesday, LA
NOW = FROZEN_NOW  # 10:00 AM LA
LOC = Location.gardena


# --- time helpers -----------------------------------------------------------------


def test_local_to_utc_winter_is_utc_minus_8():
    assert r.local_to_utc(date(2026, 12, 5), time(19, 30)) == datetime(
        2026, 12, 6, 3, 30, tzinfo=UTC
    )


def test_local_to_utc_summer_is_utc_minus_7():
    assert r.local_to_utc(date(2026, 7, 4), time(19, 30)) == datetime(2026, 7, 5, 2, 30, tzinfo=UTC)


def test_today_local_rolls_over_at_la_midnight():
    # 07:59 UTC on Dec 3 is still Dec 2 in LA.
    assert r.today_local(datetime(2026, 12, 3, 7, 59, tzinfo=UTC)) == date(2026, 12, 2)
    assert r.today_local(datetime(2026, 12, 3, 8, 0, tzinfo=UTC)) == date(2026, 12, 3)


@pytest.mark.parametrize(
    "t,expected",
    [
        (time(0, 5), "12:05 AM"),
        (time(11, 0), "11:00 AM"),
        (time(12, 0), "12:00 PM"),
        (time(19, 30), "7:30 PM"),
    ],
)
def test_format_time(t, expected):
    assert r.format_time(t) == expected


def test_format_date():
    assert r.format_date(date(2026, 12, 5)) == "Sat, Dec 5"


def test_slots_follow_hours_and_step():
    slots = r.slots_for(LOC, TODAY)
    first, last = restaurant.booking_window(LOC, TODAY.weekday())
    assert slots[0] == first and slots[-1] == last
    assert all(s.minute % restaurant.SLOT_MINUTES == 0 for s in slots)


def test_slots_empty_on_closed_day(monkeypatch):
    monkeypatch.delitem(restaurant.OPENING_HOURS[LOC], TODAY.weekday())
    assert r.slots_for(LOC, TODAY) == []


@pytest.mark.parametrize(
    "location,day,first,last",
    [
        # Mon-Thu 11:00-8:30, Fri 11:00-9:30, Sun 9:30-8:30; last booking 1 h before close.
        (Location.cerritos, date(2026, 12, 7), time(11, 0), time(19, 30)),  # Mon
        (Location.gardena, date(2026, 12, 10), time(11, 0), time(19, 30)),  # Thu
        (Location.cerritos, date(2026, 12, 4), time(11, 0), time(20, 30)),  # Fri
        (Location.cerritos, date(2026, 12, 5), time(11, 0), time(20, 30)),  # Sat
        (Location.gardena, date(2026, 12, 5), time(9, 30), time(20, 30)),  # Sat
        (Location.cerritos, date(2026, 12, 6), time(9, 30), time(19, 30)),  # Sun
        (Location.gardena, date(2026, 12, 6), time(9, 30), time(19, 30)),  # Sun
    ],
)
def test_real_booking_hours(location, day, first, last):
    slots = r.slots_for(location, day)
    assert (slots[0], slots[-1]) == (first, last)


# --- booking rules ----------------------------------------------------------------


def test_valid_booking_returns_utc():
    assert r.validate_booking(LOC, TODAY, time(19, 0), 4, NOW) == datetime(
        2026, 12, 3, 3, 0, tzinfo=UTC
    )


def test_max_party_allowed():
    r.validate_booking(LOC, TODAY, time(19, 0), restaurant.MAX_ONLINE_PARTY_SIZE, NOW)


@pytest.mark.parametrize(
    "day,at,party,code",
    [
        (TODAY, time(19, 0), 13, "party_too_large"),
        (TODAY - timedelta(days=1), time(19, 0), 2, "past"),
        (TODAY, time(10, 15), 2, "outside_hours"),  # before opening (and too soon)
        (TODAY, time(20, 45), 2, "outside_hours"),  # after last seating
        (TODAY, time(19, 10), 2, "off_slot"),
        (TODAY + timedelta(days=restaurant.MAX_DAYS_AHEAD + 1), time(19, 0), 2, "too_far"),
    ],
)
def test_booking_rule_violations(day, at, party, code):
    with pytest.raises(r.BookingRuleError) as exc:
        r.validate_booking(LOC, day, at, party, NOW)
    assert exc.value.code == code
    assert exc.value.message  # guest-facing text


def test_too_soon_respects_lead_time():
    now = datetime(2026, 12, 2, 19, 50, tzinfo=UTC)  # 11:50 AM LA
    with pytest.raises(r.BookingRuleError) as exc:
        r.validate_booking(LOC, TODAY, time(12, 0), 2, now)
    assert exc.value.code == "too_soon"
    r.validate_booking(LOC, TODAY, time(12, 30), 2, now)  # 40 min out is fine


def test_party_too_large_message_says_call():
    with pytest.raises(r.BookingRuleError) as exc:
        r.validate_booking(LOC, TODAY, time(19, 0), 20, NOW)
    assert "call" in exc.value.message


def test_closed_day(monkeypatch):
    monkeypatch.delitem(restaurant.OPENING_HOURS[LOC], TODAY.weekday())
    with pytest.raises(r.BookingRuleError) as exc:
        r.validate_booking(LOC, TODAY, time(19, 0), 2, NOW)
    assert exc.value.code == "closed"


def test_confirm_code_is_six_digits():
    codes = {r.new_confirm_code() for _ in range(200)}
    assert all(len(c) == 6 and c.isdigit() for c in codes)
    assert len(codes) > 150  # random, not constant


# --- transitions --------------------------------------------------------------------

P, C, S, X, N = (
    ReservationStatus.pending,
    ReservationStatus.confirmed,
    ReservationStatus.seated,
    ReservationStatus.cancelled,
    ReservationStatus.no_show,
)


@pytest.mark.parametrize(
    "current,target,ok",
    [
        (P, C, True),
        (P, X, True),
        (P, S, False),
        (P, N, False),
        (C, S, True),
        (C, X, True),
        (C, N, True),
        (C, P, False),
        (S, X, False),
        (X, C, False),
        (N, S, False),
    ],
)
def test_reservation_transitions(current, target, ok):
    assert r.can_transition(current, target) is ok


def test_every_reservation_status_has_rules():
    assert set(r.ALLOWED_TRANSITIONS) == set(ReservationStatus)


# --- rate limiter -------------------------------------------------------------------


class Tick:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_sliding_window_blocks_then_recovers():
    tick = Tick()
    lim = SlidingWindowLimiter(2, 60, clock=tick)
    for _ in range(2):
        assert lim.would_allow("k")
        lim.record("k")
    assert not lim.would_allow("k")
    tick.t = 60.5
    assert lim.would_allow("k")


def test_sliding_window_keys_are_independent_and_pruned():
    tick = Tick()
    lim = SlidingWindowLimiter(1, 10, clock=tick)
    lim.record("a")
    assert not lim.would_allow("a")
    assert lim.would_allow("b")
    tick.t = 11
    assert lim.would_allow("a")
    assert "a" not in lim._hits  # idle keys don't accumulate


def test_reservation_limiters_need_both_phone_and_ip_room():
    tick = Tick()
    lims = ReservationLimiters(
        per_phone=SlidingWindowLimiter(2, 60, clock=tick),
        per_ip=SlidingWindowLimiter(3, 60, clock=tick),
    )
    assert lims.allow("+1555", "1.1.1.1")
    assert lims.allow("+1555", "1.1.1.1")
    assert not lims.allow("+1555", "1.1.1.1")  # phone limit
    assert lims.allow("+1666", "1.1.1.1")
    assert not lims.allow("+1777", "1.1.1.1")  # IP limit
    # A refused attempt didn't use up the other key's budget.
    assert lims.allow("+1777", "2.2.2.2")
