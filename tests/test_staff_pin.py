"""Staff PIN: the host page and staff API need it; guest pages and booking never do."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app import auth
from app.auth import get_login_limiter
from app.clock import get_now
from app.config import Settings, get_settings
from app.db import get_db
from app.main import create_app
from app.notify import get_notifier
from app.ratelimit import SlidingWindowLimiter, get_reservation_limiters

PIN = "2468"
PROD = Settings(staff_pin=PIN, secret_key="test-secret", public_base_url="https://waitlist.test")


def make_client(settings, db_session, notifier, clock, limiters, login_limiter):
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_notifier] = lambda: notifier
    app.dependency_overrides[get_now] = clock
    app.dependency_overrides[get_reservation_limiters] = lambda: limiters
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_login_limiter] = lambda: login_limiter
    # https base so the Secure cookie is sent back, like on Fly.
    return TestClient(app, base_url="https://testserver", follow_redirects=False)


@pytest.fixture
def login_limiter():
    return SlidingWindowLimiter(*auth.LOGIN_ATTEMPTS)


@pytest.fixture
def pin_client(db_session, notifier, clock, limiters, login_limiter) -> Iterator[TestClient]:
    with make_client(PROD, db_session, notifier, clock, limiters, login_limiter) as c:
        yield c


def sign_in(c, pin=PIN, next_url="/host"):
    return c.post("/host/login", data={"pin": pin, "next": next_url})


STAFF_CALLS = [
    ("get", "/api/waitlist", None),
    ("post", "/api/waitlist", {}),
    ("put", "/api/waitlist/1/seat", None),
    ("put", "/api/waitlist/1/no-show", None),
    ("get", "/api/reservations", None),
    ("post", "/api/reservations/staff", {}),
    ("put", "/api/reservations/1/seat", None),
    ("put", "/api/reservations/1/no-show", None),
]


# --- locked without the PIN --------------------------------------------------------


def test_host_page_redirects_to_pin_page_keeping_location(pin_client):
    resp = pin_client.get("/host?location=gardena")
    assert resp.status_code == 303
    assert resp.headers["location"] == "/host/login?next=/host%3Flocation%3Dgardena"
    page = pin_client.get(resp.headers["location"])
    assert page.status_code == 200 and "Staff PIN" in page.text
    assert 'name="next" value="/host?location=gardena"' in page.text


@pytest.mark.parametrize("method,path,body", STAFF_CALLS)
def test_staff_api_needs_pin(pin_client, sms, method, path, body):
    resp = getattr(pin_client, method)(path, **({"json": body} if body is not None else {}))
    assert resp.status_code == 401
    assert sms.sent == []


def test_guest_side_never_needs_pin(pin_client, sms):
    assert pin_client.get("/reserve").status_code == 200
    booking = {
        "location": "gardena",
        "date": "2026-12-02",
        "time": "19:30",
        "party_size": 2,
        "name": "Rosa",
        "phone": "562-555-1234",
    }
    assert pin_client.post("/api/reservations", json=booking).status_code == 201
    assert pin_client.get("/c/unknown").status_code == 404  # reachable, just unknown
    assert pin_client.get("/health").status_code == 200
    assert pin_client.get("/host-sw.js").status_code == 200


# --- signing in ----------------------------------------------------------------------


def test_right_pin_signs_tablet_in_for_30_days(pin_client):
    resp = sign_in(pin_client, next_url="/host?location=gardena")
    assert resp.status_code == 303 and resp.headers["location"] == "/host?location=gardena"
    cookie = resp.headers["set-cookie"]
    assert auth.COOKIE_NAME in cookie
    assert "HttpOnly" in cookie and "Secure" in cookie and "samesite=lax" in cookie.lower()
    assert f"Max-Age={30 * 24 * 3600}" in cookie

    page = pin_client.get("/host?location=gardena")
    assert page.status_code == 200 and 'id="add-form"' in page.text
    assert 'action="/host/logout"' in page.text  # Lock button
    assert pin_client.get("/api/waitlist").status_code == 200


def test_wrong_pin_is_refused(pin_client):
    resp = sign_in(pin_client, pin="1111")
    assert resp.status_code == 401 and "Wrong PIN" in resp.text
    assert pin_client.get("/api/waitlist").status_code == 401


def test_too_many_wrong_pins_locks_out_that_ip(pin_client):
    for _ in range(auth.LOGIN_ATTEMPTS[0]):
        assert sign_in(pin_client, pin="0000").status_code == 401
    resp = sign_in(pin_client)  # even the right PIN waits now
    assert resp.status_code == 429 and "Too many wrong PINs" in resp.text


def test_lock_signs_out(pin_client):
    sign_in(pin_client)
    resp = pin_client.post("/host/logout")
    assert resp.status_code == 303 and resp.headers["location"] == "/host/login"
    assert pin_client.get("/api/waitlist").status_code == 401


@pytest.mark.parametrize("bad", ["https://evil.example/", "//evil.example", "/reserve", None])
def test_next_only_goes_back_into_host(pin_client, bad):
    resp = sign_in(pin_client, next_url=bad)
    assert resp.headers["location"] == "/host"


def test_changing_pin_signs_every_tablet_out(
    db_session, notifier, clock, limiters, login_limiter, pin_client
):
    sign_in(pin_client)
    cookie = pin_client.cookies.get(auth.COOKIE_NAME)
    new_pin = Settings(
        staff_pin="9753", secret_key="test-secret", public_base_url=PROD.public_base_url
    )
    assert auth.session_valid(PROD, cookie)
    assert not auth.session_valid(new_pin, cookie)


# --- the signed cookie ------------------------------------------------------------------


def test_session_expires_after_30_days():
    cookie = auth.make_session(PROD, now=1_000_000)
    assert auth.session_valid(PROD, cookie, now=1_000_000 + auth.SESSION_SECONDS - 1)
    assert not auth.session_valid(PROD, cookie, now=1_000_000 + auth.SESSION_SECONDS)


@pytest.mark.parametrize("cookie", [None, "", "abc", "123.", "x.y", "123.deadbeef"])
def test_forged_or_garbled_cookie_rejected(cookie):
    assert not auth.session_valid(PROD, cookie)


def test_tampered_timestamp_rejected():
    issued, sig = auth.make_session(PROD, now=1_000_000).split(".")
    assert not auth.session_valid(PROD, f"{int(issued) + 1}.{sig}", now=1_000_100)


# --- no PIN configured -------------------------------------------------------------------


def test_no_pin_on_local_address_stays_open_for_development(
    db_session, notifier, clock, limiters, login_limiter
):
    dev = Settings(public_base_url="http://localhost:8000")
    with make_client(dev, db_session, notifier, clock, limiters, login_limiter) as c:
        assert c.get("/host").status_code == 200
        assert c.get("/api/waitlist").status_code == 200
        assert 'action="/host/logout"' not in c.get("/host").text  # nothing to lock
        assert c.post("/host/login", data={"pin": "x"}).headers["location"] == "/host"


def test_no_pin_on_public_address_locks_staff_side(
    db_session, notifier, clock, limiters, login_limiter
):
    forgot = Settings(public_base_url="https://waitlist.test")
    with make_client(forgot, db_session, notifier, clock, limiters, login_limiter) as c:
        page = c.get("/host")
        assert page.status_code == 503 and "isn't set up yet" in page.text
        assert c.get("/host/login").status_code == 503
        assert c.post("/host/login", data={"pin": "1234"}).status_code == 503
        assert c.get("/api/waitlist").status_code == 503
        assert c.get("/reserve").status_code == 200  # guests unaffected


# --- settings -----------------------------------------------------------------------------


@pytest.mark.parametrize("pin", ["123", "12ab", "1234567890123"])
def test_pin_must_be_4_to_12_digits(pin):
    with pytest.raises(ValueError):
        Settings(staff_pin=pin)


def test_blank_pin_means_not_set():
    assert Settings(staff_pin="  ", secret_key="").staff_pin is None
