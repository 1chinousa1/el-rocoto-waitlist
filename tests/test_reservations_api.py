"""Reservation API and pages, end to end through HTTP with a frozen clock and an SMS spy."""

import re
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.models import Reservation, ReservationStatus
from tests.conftest import TEST_PUBLIC_BASE_URL

# Frozen now: Wed 2026-12-02 10:00 AM LA. Default booking: tonight 7:30 PM.
BOOKING = {
    "location": "gardena",
    "date": "2026-12-02",
    "time": "19:30",
    "party_size": 4,
    "name": "Rosa",
    "phone": "(562) 555-1234",
}


def book(client, **overrides):
    return client.post("/api/reservations", json=BOOKING | overrides)


def code_from(sms) -> str:
    return re.search(r"code is (\d{6})", sms.sent[-1].body).group(1)


def load(db_session, token) -> Reservation:
    db_session.expire_all()
    return db_session.scalars(select(Reservation).where(Reservation.cancel_token == token)).one()


@pytest.fixture
def pending(client, sms):
    """A pending booking: (token, code)."""
    resp = book(client)
    assert resp.status_code == 201, resp.text
    return resp.json()["token"], code_from(sms)


@pytest.fixture
def confirmed(client, pending):
    token, code = pending
    assert client.post(f"/api/reservations/{token}/verify", json={"code": code}).status_code == 200
    return token


# --- create -------------------------------------------------------------------------


def test_create_makes_pending_hold_and_texts_code(client, sms, db_session):
    resp = book(client)
    assert resp.status_code == 201
    body = resp.json()
    assert body["verify_url"] == f"/reserve/verify/{body['token']}"
    assert body["expires_at"].startswith("2026-12-02T18:15:00")  # now + 15 min

    res = load(db_session, body["token"])
    assert res.status == ReservationStatus.pending
    assert res.phone == "+15625551234"
    assert res.reserved_for.replace(tzinfo=UTC) == datetime(2026, 12, 3, 3, 30, tzinfo=UTC)

    [msg] = sms.sent
    assert msg.to == "+15625551234"
    assert msg.body == (
        f"Your El Rocoto reservation code is {res.confirm_code}. "
        "Enter it to confirm your table for 4 on Wed, Dec 2 at 7:30 PM."
    )
    assert "confirm_code" not in body and res.confirm_code not in resp.text


@pytest.mark.parametrize(
    "overrides,needle",
    [
        ({"party_size": 13}, "call"),
        ({"date": "2026-12-01"}, "passed"),
        ({"time": "22:00"}, "available from 11:00 AM to 8:30 PM"),
        ({"time": "19:20"}, "15-minute"),
        ({"time": "10:15"}, "available from"),
    ],
)
def test_create_rejects_rule_violations_with_friendly_text(client, sms, overrides, needle):
    resp = book(client, **overrides)
    assert resp.status_code == 422
    assert needle in resp.json()["detail"]
    assert sms.sent == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"phone": "123"},
        {"name": " "},
        {"location": "lima"},
        {"party_size": 0},
        {"date": "not-a-date"},
        {"time": "7pm"},
    ],
)
def test_create_rejects_bad_input(client, sms, overrides):
    assert book(client, **overrides).status_code == 422
    assert sms.sent == []


def test_create_too_soon(client, clock):
    clock.advance(hours=9, minutes=10)  # 7:10 PM LA
    resp = book(client, time="19:30")
    assert resp.status_code == 422
    assert "at least 30 minutes" in resp.json()["detail"]


# --- rate limiting ------------------------------------------------------------------


def test_rate_limit_per_phone(client, sms):
    for _ in range(3):
        assert book(client).status_code == 201
    resp = book(client)
    assert resp.status_code == 429
    assert "Too many" in resp.json()["detail"]
    assert book(client, phone="310-555-0000").status_code == 201  # other phone OK
    assert len(sms.sent) == 4


def test_rate_limit_per_ip(client):
    for i in range(10):
        assert book(client, phone=f"310-555-{i:04d}").status_code == 201
    assert book(client, phone="310-555-9999").status_code == 429


def test_invalid_requests_do_not_use_rate_limit(client):
    for _ in range(5):
        assert book(client, party_size=20).status_code == 422
    assert book(client).status_code == 201


# --- verify -------------------------------------------------------------------------


def test_verify_confirms_and_texts_confirmation(client, sms, db_session, pending):
    token, code = pending
    resp = client.post(f"/api/reservations/{token}/verify", json={"code": code})
    assert resp.status_code == 200
    assert resp.json()["status"] == "confirmed"
    assert load(db_session, token).status == ReservationStatus.confirmed

    msg = sms.sent[-1]
    assert msg.body == (
        "You're confirmed at El Rocoto (Gardena) for 4 on Wed, Dec 2 at 7:30 PM. "
        f"Need to cancel? Tap: {TEST_PUBLIC_BASE_URL}/r/{token}"
    )


def test_verify_twice_is_idempotent(client, sms, confirmed):
    sent = len(sms.sent)
    resp = client.post(f"/api/reservations/{confirmed}/verify", json={"code": "000000"})
    assert resp.status_code == 200
    assert len(sms.sent) == sent  # no duplicate confirmation text


def test_wrong_code_counts_down_then_releases_hold(client, sms, db_session, pending):
    token, code = pending
    wrong = "000000" if code != "000000" else "111111"
    for left in (4, 3, 2, 1):
        resp = client.post(f"/api/reservations/{token}/verify", json={"code": wrong})
        assert resp.status_code == 400
        assert f"{left} {'try' if left == 1 else 'tries'} left" in resp.json()["detail"]
    resp = client.post(f"/api/reservations/{token}/verify", json={"code": wrong})
    assert resp.status_code == 429
    assert load(db_session, token).status == ReservationStatus.cancelled
    # Even the right code can't revive it now.
    assert client.post(f"/api/reservations/{token}/verify", json={"code": code}).status_code == 409


def test_expired_code_releases_hold(client, clock, db_session, pending):
    token, code = pending
    clock.advance(minutes=16)
    resp = client.post(f"/api/reservations/{token}/verify", json={"code": code})
    assert resp.status_code == 410
    assert "expired" in resp.json()["detail"]
    assert load(db_session, token).status == ReservationStatus.cancelled


def test_code_valid_just_before_expiry(client, clock, pending):
    token, code = pending
    clock.advance(minutes=14, seconds=59)
    assert client.post(f"/api/reservations/{token}/verify", json={"code": code}).status_code == 200


def test_verify_unknown_token(client):
    assert client.post("/api/reservations/nope/verify", json={"code": "123456"}).status_code == 404


def test_stale_pending_holds_are_swept(client, clock, db_session, pending):
    token, _ = pending
    clock.advance(minutes=20)
    client.get("/api/reservations")  # any sweep point
    assert load(db_session, token).status == ReservationStatus.cancelled


# --- staff --------------------------------------------------------------------------


def test_staff_list_shows_only_confirmed_for_today_in_order(client, sms):
    def confirm(**kw):
        token = book(client, **kw).json()["token"]
        client.post(f"/api/reservations/{token}/verify", json={"code": code_from_sms_for(sms)})
        return token

    def code_from_sms_for(spy):
        return re.search(r"code is (\d{6})", spy.sent[-1].body).group(1)

    confirm(name="Late", time="20:00", phone="310-555-0001")
    confirm(name="Early", time="12:00", phone="310-555-0002")
    confirm(name="Cerritos", location="cerritos", phone="310-555-0003")
    confirm(name="Tomorrow", date="2026-12-03", phone="310-555-0004")
    book(client, name="Unconfirmed", phone="310-555-0005")

    rows = client.get("/api/reservations?location=gardena").json()
    assert [r["name"] for r in rows] == ["Early", "Late"]
    assert rows[0]["local_time"] == "12:00 PM"
    assert rows[0]["status"] == "confirmed"
    assert "confirm_code" not in rows[0] and "cancel_token" not in rows[0]

    both = client.get("/api/reservations").json()
    assert {r["name"] for r in both} == {"Early", "Late", "Cerritos"}

    tomorrow = client.get("/api/reservations?date=2026-12-03").json()
    assert [r["name"] for r in tomorrow] == ["Tomorrow"]


def test_staff_list_minutes_late(client, clock, confirmed):
    clock.advance(hours=9, minutes=50)  # 7:50 PM LA, booking was 7:30
    [row] = client.get("/api/reservations").json()
    assert row["minutes_late"] == 20


@pytest.mark.parametrize("action,status", [("seat", "seated"), ("no-show", "no_show")])
def test_staff_seat_and_no_show(client, sms, db_session, confirmed, action, status):
    res = load(db_session, confirmed)
    sent = len(sms.sent)
    resp = client.put(f"/api/reservations/{res.id}/{action}")
    assert resp.status_code == 200
    assert resp.json()["status"] == status
    assert client.get("/api/reservations").json() == []
    assert client.put(f"/api/reservations/{res.id}/{action}").status_code == 409
    assert len(sms.sent) == sent  # no reservation texts defined for these


def test_staff_cannot_seat_pending(client, db_session, pending):
    res = load(db_session, pending[0])
    assert client.put(f"/api/reservations/{res.id}/seat").status_code == 409


def test_staff_unknown_id(client):
    assert client.put("/api/reservations/999/seat").status_code == 404


# --- customer pages -----------------------------------------------------------------


def test_reserve_form_renders_rules(client):
    resp = client.get("/reserve?location=gardena")
    assert resp.status_code == 200
    html = resp.text
    assert 'id="reserve-form"' in html and "/static/reserve.js" in html
    assert 'value="gardena"\n                 checked' in html or 'value="gardena" checked' in html
    assert '"maxParty": 12' in html
    assert 'min="2026-12-02"' in html


def test_verify_page_states(client, clock, db_session, sms, pending):
    token, code = pending
    page = client.get(f"/reserve/verify/{token}")
    assert "Enter your code" in page.text and "1234" in page.text
    assert code not in page.text  # never leak the code

    client.post(f"/api/reservations/{token}/verify", json={"code": code})
    assert "You're confirmed" in client.get(f"/reserve/verify/{token}").text


def test_verify_page_expired(client, clock, pending):
    clock.advance(minutes=30)
    assert "expired" in client.get(f"/reserve/verify/{pending[0]}").text


def test_verify_page_unknown_token(client):
    resp = client.get("/reserve/verify/nope")
    assert resp.status_code == 404 and "couldn't find" in resp.text


def test_customer_cancel_flow(client, db_session, confirmed):
    page = client.get(f"/r/{confirmed}")
    assert page.status_code == 200 and "Cancel your reservation?" in page.text
    assert "Wed, Dec 2 at 7:30 PM" in page.text
    assert load(db_session, confirmed).status == ReservationStatus.confirmed  # GET is safe

    done = client.post(f"/r/{confirmed}")
    assert "is cancelled" in done.text
    assert load(db_session, confirmed).status == ReservationStatus.cancelled
    assert client.get("/api/reservations").json() == []
    assert "is cancelled" in client.post(f"/r/{confirmed}").text  # double submit OK


def test_customer_can_cancel_pending(client, db_session, pending):
    client.post(f"/r/{pending[0]}")
    assert load(db_session, pending[0]).status == ReservationStatus.cancelled


def test_customer_cannot_cancel_after_seated(client, db_session, confirmed):
    res = load(db_session, confirmed)
    client.put(f"/api/reservations/{res.id}/seat")
    for resp in (client.get(f"/r/{confirmed}"), client.post(f"/r/{confirmed}")):
        assert "no longer active" in resp.text
    assert load(db_session, confirmed).status == ReservationStatus.seated


@pytest.mark.parametrize("method", ["get", "post"])
def test_customer_cancel_unknown_token(client, method):
    resp = getattr(client, method)("/r/nope")
    assert resp.status_code == 404 and "couldn't find" in resp.text


def test_reservation_sms_failure_does_not_break_booking(client, notifier, db_session):
    class Boom:
        def send(self, to, body):
            raise RuntimeError("down")

    notifier.sender = Boom()
    resp = book(client)
    assert resp.status_code == 201
    assert load(db_session, resp.json()["token"]).status == ReservationStatus.pending


def test_confirmed_page_links_to_cancel(client, confirmed):
    page = client.get(f"/reserve/verify/{confirmed}").text
    assert f'href="/r/{confirmed}"' in page
    assert "We texted you a confirmation" in page


def test_confirmation_text_turned_off(client, sms, notifier, pending):
    notifier.skip_events = frozenset({"reservation_confirmed"})
    token, code = pending
    sent = len(sms.sent)
    assert client.post(f"/api/reservations/{token}/verify", json={"code": code}).status_code == 200
    assert len(sms.sent) == sent  # code text only, no confirmation text
    page = client.get(f"/reserve/verify/{token}").text
    assert "Bookmark this page" in page and f'href="/r/{token}"' in page


# --- staff-added reservations (host stand) ------------------------------------------

STAFF = {
    "location": "gardena",
    "date": "2026-12-02",
    "time": "19:10",  # staff aren't held to 15-minute slots
    "party_size": 20,  # or to the online party limit
    "name": "Familia Huaman",
    "phone": "562-555-7777",
    "send_text": False,
}


def staff_add(client, **overrides):
    return client.post("/api/reservations/staff", json=STAFF | overrides)


def test_staff_add_without_text_is_confirmed_and_silent(client, sms, db_session):
    resp = staff_add(client)
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "confirmed"
    assert body["local_date"] == "Wed, Dec 2" and body["local_time"] == "7:10 PM"
    assert "confirm_code" not in body and "cancel_token" not in body
    assert sms.sent == []
    assert [r["name"] for r in client.get("/api/reservations?location=gardena").json()] == [
        "Familia Huaman"
    ]


def test_staff_add_with_text_sends_confirmation_and_cancel_link(client, sms, db_session):
    resp = staff_add(client, send_text=True)
    res = db_session.get(Reservation, resp.json()["id"])
    [msg] = sms.sent
    assert msg.to == "+15625557777"
    assert msg.body == (
        "You're confirmed at El Rocoto (Gardena) for 20 on Wed, Dec 2 at 7:10 PM. "
        f"Need to cancel? Tap: {TEST_PUBLIC_BASE_URL}/r/{res.cancel_token}"
    )
    # The guest's link works like an online booking's.
    assert client.post(f"/r/{res.cancel_token}").status_code == 200
    db_session.expire_all()
    assert db_session.get(Reservation, res.id).status == ReservationStatus.cancelled


def test_staff_text_is_sent_even_in_low_cost_mode(client, sms, notifier):
    # Staff chose to text, so the "confirmation text off" setting doesn't apply.
    notifier.skip_events = frozenset({"reservation_confirmed"})
    staff_add(client, send_text=True)
    assert len(sms.sent) == 1


def test_staff_add_future_day_not_in_todays_list(client):
    assert staff_add(client, date="2026-12-24", time="13:00").status_code == 201
    assert client.get("/api/reservations").json() == []
    [row] = client.get("/api/reservations?date=2026-12-24").json()
    assert row["local_time"] == "1:00 PM"


@pytest.mark.parametrize(
    "overrides,needle",
    [
        ({"time": "09:59"}, "already passed"),  # frozen now is 10:00 AM
        ({"date": "2026-12-01"}, "already passed"),
        ({"date": "2028-01-15"}, "more than a year"),
    ],
)
def test_staff_add_rejects_past_and_far_future(client, sms, overrides, needle):
    resp = staff_add(client, send_text=True, **overrides)
    assert resp.status_code == 422
    assert needle in resp.json()["detail"]
    assert sms.sent == []


@pytest.mark.parametrize(
    "overrides",
    [{"party_size": 31}, {"party_size": 0}, {"phone": "12"}, {"name": ""}, {"send_text": None}],
)
def test_staff_add_rejects_bad_input(client, overrides):
    assert staff_add(client, **overrides).status_code == 422


def test_staff_add_not_rate_limited(client):
    for i in range(5):
        assert staff_add(client, phone="562-555-7777", name=f"Guest {i}").status_code == 201
