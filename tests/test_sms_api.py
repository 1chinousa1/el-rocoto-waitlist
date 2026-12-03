"""The API sends the right SMS for each event, and SMS failures never break an endpoint."""

import logging

import pytest
from sqlalchemy import select

from app.models import WaitlistEntry, WaitlistStatus
from tests.conftest import TEST_PUBLIC_BASE_URL
from tests.factories import make_entry


def add(client, **overrides):
    body = {
        "location": "cerritos",
        "name": "Rosa",
        "phone": "(562) 555-1234",
        "party_size": 4,
        "quoted_wait_minutes": 20,
    } | overrides
    return client.post("/api/waitlist", json=body)


def test_join_sms_sent_with_working_cancel_link(client, sms, db_session):
    resp = add(client, location="gardena", quoted_wait_minutes=15)
    assert resp.status_code == 201

    token = db_session.scalars(select(WaitlistEntry.cancel_token)).one()
    link = f"{TEST_PUBLIC_BASE_URL}/c/{token}"
    [msg] = sms.sent
    assert msg.to == "+15625551234"  # normalized
    assert msg.body == (
        "Hi Rosa! You're on the waitlist at El Rocoto (Gardena). "
        f"Estimated wait ~15 min. Need to cancel? Tap: {link}"
    )

    # The link in the text actually opens this customer's cancel page.
    page = client.get(link.removeprefix(TEST_PUBLIC_BASE_URL))
    assert page.status_code == 200 and "Are you sure" in page.text


def test_seat_sends_ready_sms(client, sms, db_session):
    entry = make_entry(db_session, name="Luis")
    client.put(f"/api/waitlist/{entry.id}/seat")
    [msg] = sms.sent
    assert msg.to == entry.phone
    assert msg.body == (
        "Hi Luis, please come to the front of the host stand — your table should be ready shortly."
    )


def test_no_show_sends_no_show_sms(client, sms, db_session):
    entry = make_entry(db_session, name="Luis")
    client.put(f"/api/waitlist/{entry.id}/no-show")
    [msg] = sms.sent
    assert msg.to == entry.phone
    assert msg.body.startswith("Hi Luis, we released your table")


def test_full_flow_sends_one_message_per_event(client, sms):
    a = add(client, name="A").json()
    b = add(client, name="B").json()
    client.put(f"/api/waitlist/{a['id']}/seat")
    client.put(f"/api/waitlist/{b['id']}/no-show")
    kinds = [m.body.split(",")[0].split("!")[0] for m in sms.sent]
    assert len(sms.sent) == 4
    assert kinds == ["Hi A", "Hi B", "Hi A", "Hi B"]
    assert "waitlist" in sms.sent[0].body and "ready" in sms.sent[2].body
    assert "released" in sms.sent[3].body


@pytest.mark.parametrize("action", ["seat", "no-show"])
def test_no_sms_when_status_change_rejected(client, sms, db_session, action):
    entry = make_entry(db_session, status=WaitlistStatus.cancelled)
    assert client.put(f"/api/waitlist/{entry.id}/{action}").status_code == 409
    assert client.put(f"/api/waitlist/9999/{action}").status_code == 404
    assert sms.sent == []


def test_no_sms_on_invalid_add(client, sms):
    assert add(client, phone="123").status_code == 422
    assert sms.sent == []


def test_customer_cancel_sends_no_sms(client, sms, db_session):
    entry = make_entry(db_session)
    client.get(f"/c/{entry.cancel_token}")
    client.post(f"/c/{entry.cancel_token}")
    assert sms.sent == []


# --- failures never crash endpoints ---------------------------------------


class ExplodingSender:
    def send(self, to: str, body: str) -> None:
        raise RuntimeError("twilio is down")


@pytest.fixture
def broken_sms(notifier):
    notifier.sender = ExplodingSender()


def test_add_succeeds_when_sms_fails(client, broken_sms, db_session, caplog):
    with caplog.at_level(logging.ERROR, logger="app.notify"):
        resp = add(client)
    assert resp.status_code == 201
    assert db_session.scalars(select(WaitlistEntry)).one().status == WaitlistStatus.waiting
    assert "SMS failed: event=join" in caplog.text


@pytest.mark.parametrize(
    "action,status,event",
    [
        ("seat", WaitlistStatus.seated, "ready"),
        ("no-show", WaitlistStatus.no_show, "no_show"),
    ],
)
def test_status_change_succeeds_when_sms_fails(
    client, broken_sms, db_session, caplog, action, status, event
):
    entry = make_entry(db_session)
    with caplog.at_level(logging.ERROR, logger="app.notify"):
        resp = client.put(f"/api/waitlist/{entry.id}/{action}")
    assert resp.status_code == 200
    db_session.refresh(entry)
    assert entry.status == status
    assert f"SMS failed: event={event}" in caplog.text


def test_low_cost_mode_sends_only_table_ready(client, sms, notifier):
    notifier.skip_events = frozenset({"join", "no_show"})
    first = add(client).json()["id"]
    second = add(client, name="Luis", phone="310-555-0000").json()["id"]
    client.put(f"/api/waitlist/{first}/seat")
    client.put(f"/api/waitlist/{second}/no-show")
    assert [m.body.split(",")[0] for m in sms.sent] == ["Hi Rosa"]
    assert "table should be ready" in sms.sent[0].body
