import pytest

from app.models import Location, WaitlistStatus
from tests.factories import make_entry


def is_html(resp) -> bool:
    return resp.headers["content-type"].startswith("text/html")


# --- confirm page ---------------------------------------------------------


def test_confirm_page_shows_details_and_does_not_cancel(client, db_session):
    entry = make_entry(db_session, location=Location.gardena, party_size=3)
    resp = client.get(f"/c/{entry.cancel_token}")
    assert resp.status_code == 200 and is_html(resp)
    assert "Are you sure" in resp.text
    assert "Rosa" in resp.text and "Gardena" in resp.text and "party of 3" in resp.text
    assert f'action="/c/{entry.cancel_token}"' in resp.text
    assert f'href="/c/{entry.cancel_token}/keep"' in resp.text
    # GET must never mutate (link previewers prefetch SMS links).
    db_session.refresh(entry)
    assert entry.status == WaitlistStatus.waiting


# --- cancel ---------------------------------------------------------------


def test_cancel_flips_status_and_leaves_list(client, db_session):
    entry = make_entry(db_session)
    resp = client.post(f"/c/{entry.cancel_token}")
    assert resp.status_code == 200 and is_html(resp)
    assert "off the waitlist" in resp.text
    db_session.refresh(entry)
    assert entry.status == WaitlistStatus.cancelled
    assert client.get("/api/waitlist").json() == []


def test_cancel_twice_is_friendly(client, db_session):
    entry = make_entry(db_session)
    client.post(f"/c/{entry.cancel_token}")
    resp = client.post(f"/c/{entry.cancel_token}")
    assert resp.status_code == 200
    assert "off the waitlist" in resp.text


def test_confirm_page_after_cancel_shows_done(client, db_session):
    entry = make_entry(db_session, status=WaitlistStatus.cancelled)
    resp = client.get(f"/c/{entry.cancel_token}")
    assert resp.status_code == 200
    assert "off the waitlist" in resp.text


@pytest.mark.parametrize(
    "status,phrase",
    [(WaitlistStatus.seated, "called to be seated"), (WaitlistStatus.no_show, "released")],
)
def test_cancel_after_seat_or_no_show_does_not_change_status(client, db_session, status, phrase):
    entry = make_entry(db_session, status=status)
    for resp in (
        client.get(f"/c/{entry.cancel_token}"),
        client.post(f"/c/{entry.cancel_token}"),
        client.get(f"/c/{entry.cancel_token}/keep"),
    ):
        assert resp.status_code == 200 and is_html(resp)
        assert "no longer active" in resp.text and phrase in resp.text
    db_session.refresh(entry)
    assert entry.status == status


def test_cancel_only_affects_own_entry(client, db_session):
    mine = make_entry(db_session, name="Mine")
    other = make_entry(db_session, name="Other")
    client.post(f"/c/{mine.cancel_token}")
    db_session.refresh(other)
    assert other.status == WaitlistStatus.waiting


# --- keep -----------------------------------------------------------------


def test_keep_page_keeps_exact_spot(client, db_session):
    first = make_entry(db_session, name="First", minutes_ago=20)
    me = make_entry(db_session, name="Me", minutes_ago=10)
    make_entry(db_session, name="Later", minutes_ago=1)

    client.get(f"/c/{me.cancel_token}")  # opened the link...
    resp = client.get(f"/c/{me.cancel_token}/keep")  # ...and backed out
    assert resp.status_code == 200 and is_html(resp)
    assert "still on the list" in resp.text
    assert "#2" in resp.text

    db_session.refresh(me)
    assert me.status == WaitlistStatus.waiting
    names = [e["name"] for e in client.get("/api/waitlist").json()]
    assert names == ["First", "Me", "Later"]
    assert first.id  # ordering unchanged


# --- bad tokens -----------------------------------------------------------


@pytest.mark.parametrize("path", ["/c/{t}", "/c/{t}/keep"])
@pytest.mark.parametrize("token", ["not-a-real-token", "1"])
def test_unknown_token_get_is_friendly_404(client, db_session, path, token):
    make_entry(db_session)  # id 1 exists; ids must never work as tokens
    resp = client.get(path.format(t=token))
    assert resp.status_code == 404 and is_html(resp)
    assert "couldn't find" in resp.text


def test_unknown_token_post_is_friendly_404(client, db_session):
    entry = make_entry(db_session)
    resp = client.post("/c/not-a-real-token")
    assert resp.status_code == 404 and is_html(resp)
    db_session.refresh(entry)
    assert entry.status == WaitlistStatus.waiting


def test_customer_names_are_html_escaped(client, db_session):
    entry = make_entry(db_session, name="<script>x</script>")
    resp = client.get(f"/c/{entry.cancel_token}")
    assert "<script>x</script>" not in resp.text
    assert "&lt;script&gt;" in resp.text
