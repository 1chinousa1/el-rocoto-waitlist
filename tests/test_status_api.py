import pytest

from app.models import WaitlistStatus
from tests.factories import make_entry


@pytest.mark.parametrize(
    "action,expected",
    [("seat", WaitlistStatus.seated), ("no-show", WaitlistStatus.no_show)],
)
def test_status_change_happy_path(client, db_session, action, expected):
    entry = make_entry(db_session)
    resp = client.put(f"/api/waitlist/{entry.id}/{action}")
    assert resp.status_code == 200
    assert resp.json()["status"] == expected.value
    db_session.refresh(entry)
    assert entry.status == expected


@pytest.mark.parametrize("action", ["seat", "no-show"])
def test_status_change_removes_from_waiting_list(client, db_session, action):
    entry = make_entry(db_session)
    other = make_entry(db_session, name="Luis")
    client.put(f"/api/waitlist/{entry.id}/{action}")
    ids = [e["id"] for e in client.get("/api/waitlist").json()]
    assert ids == [other.id]


@pytest.mark.parametrize("action", ["seat", "no-show"])
def test_status_change_unknown_id_404(client, action):
    assert client.put(f"/api/waitlist/9999/{action}").status_code == 404


@pytest.mark.parametrize("action", ["seat", "no-show"])
@pytest.mark.parametrize(
    "status", [WaitlistStatus.seated, WaitlistStatus.cancelled, WaitlistStatus.no_show]
)
def test_status_change_conflict_when_not_waiting(client, db_session, action, status):
    entry = make_entry(db_session, status=status)
    resp = client.put(f"/api/waitlist/{entry.id}/{action}")
    assert resp.status_code == 409
    db_session.refresh(entry)
    assert entry.status == status


def test_rows_are_never_deleted(client, db_session):
    entry = make_entry(db_session)
    client.put(f"/api/waitlist/{entry.id}/no-show")
    db_session.expire_all()
    assert db_session.get(type(entry), entry.id) is not None
