from datetime import timedelta

from sqlalchemy import select

from app.models import WaitlistEntry, WaitlistStatus
from app.timeutils import utcnow


def make(client, **overrides):
    body = {
        "location": "cerritos",
        "name": "Rosa",
        "phone": "(562) 555-1234",
        "party_size": 4,
        "quoted_wait_minutes": 20,
    } | overrides
    return client.post("/api/waitlist", json=body)


def test_add_entry_returns_created(client):
    resp = make(client)
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "Rosa"
    assert data["phone"] == "+15625551234"
    assert data["status"] == "waiting"
    assert data["location"] == "cerritos"
    assert data["minutes_waited"] == 0
    assert data["over_quote"] is False
    assert "cancel_token" not in data


def test_add_entry_sets_server_fields(client, db_session):
    make(client)
    entry = db_session.scalars(select(WaitlistEntry)).one()
    assert entry.status == WaitlistStatus.waiting
    assert len(entry.cancel_token) >= 20
    assert entry.arrived_at is not None
    assert entry.updated_at is not None


def test_cancel_tokens_are_unique(client, db_session):
    make(client)
    make(client, name="Luis")
    tokens = db_session.scalars(select(WaitlistEntry.cancel_token)).all()
    assert len(set(tokens)) == 2


def test_list_returns_waiting_oldest_first(client, db_session):
    make(client, name="First")
    make(client, name="Second")
    # Make "Second" older than "First".
    second = db_session.scalars(select(WaitlistEntry).where(WaitlistEntry.name == "Second")).one()
    second.arrived_at = utcnow() - timedelta(minutes=10)
    db_session.commit()

    names = [e["name"] for e in client.get("/api/waitlist").json()]
    assert names == ["Second", "First"]


def test_list_filters_by_location(client):
    make(client, name="C1", location="cerritos")
    make(client, name="G1", location="gardena")
    make(client, name="C2", location="cerritos")

    cerritos = [e["name"] for e in client.get("/api/waitlist?location=cerritos").json()]
    gardena = [e["name"] for e in client.get("/api/waitlist?location=gardena").json()]
    assert cerritos == ["C1", "C2"]
    assert gardena == ["G1"]


def test_list_excludes_non_waiting(client, db_session):
    make(client, name="Waiting")
    make(client, name="Seated")
    seated = db_session.scalars(select(WaitlistEntry).where(WaitlistEntry.name == "Seated")).one()
    seated.status = WaitlistStatus.seated
    db_session.commit()

    names = [e["name"] for e in client.get("/api/waitlist").json()]
    assert names == ["Waiting"]


def test_list_flags_over_quote(client, db_session):
    make(client, quoted_wait_minutes=15)
    entry = db_session.scalars(select(WaitlistEntry)).one()
    entry.arrived_at = utcnow() - timedelta(minutes=20)
    db_session.commit()

    [data] = client.get("/api/waitlist").json()
    assert data["minutes_waited"] == 20
    assert data["over_quote"] is True


def test_list_rejects_unknown_location(client):
    assert client.get("/api/waitlist?location=lima").status_code == 422


def test_add_rejects_bad_phone(client):
    assert make(client, phone="12345").status_code == 422


def test_add_rejects_blank_name(client):
    assert make(client, name="   ").status_code == 422


def test_add_rejects_bad_party_size(client):
    assert make(client, party_size=0).status_code == 422
    assert make(client, party_size=31).status_code == 422


def test_add_rejects_unknown_location(client):
    assert make(client, location="lima").status_code == 422


def test_add_rejects_negative_quote(client):
    assert make(client, quoted_wait_minutes=-5).status_code == 422
