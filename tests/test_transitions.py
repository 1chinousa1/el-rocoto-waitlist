import pytest

from app import waitlist
from app.models import Location, WaitlistStatus
from tests.factories import make_entry

W, S, C, N = (
    WaitlistStatus.waiting,
    WaitlistStatus.seated,
    WaitlistStatus.cancelled,
    WaitlistStatus.no_show,
)


@pytest.mark.parametrize("target", [S, C, N])
def test_waiting_can_move_to_any_final_status(target):
    assert waitlist.can_transition(W, target)


@pytest.mark.parametrize("current", [S, C, N])
@pytest.mark.parametrize("target", [W, S, C, N])
def test_final_statuses_cannot_move(current, target):
    assert not waitlist.can_transition(current, target)


def test_waiting_to_waiting_not_allowed():
    assert not waitlist.can_transition(W, W)


def test_every_status_has_rules():
    assert set(waitlist.ALLOWED_TRANSITIONS) == set(WaitlistStatus)


def test_transition_updates_status_and_timestamp(db_session):
    entry = make_entry(db_session)
    before = entry.updated_at
    waitlist.transition(db_session, entry, S)
    assert entry.status == S
    assert entry.updated_at >= before


def test_invalid_transition_raises_and_leaves_row(db_session):
    entry = make_entry(db_session, status=C)
    with pytest.raises(waitlist.InvalidTransitionError) as exc:
        waitlist.transition(db_session, entry, S)
    assert "cancelled" in str(exc.value) and "seated" in str(exc.value)
    db_session.refresh(entry)
    assert entry.status == C


def test_position_in_line_per_location(db_session):
    a = make_entry(db_session, name="A", minutes_ago=30)
    make_entry(db_session, name="Seated", minutes_ago=25, status=S)
    make_entry(db_session, name="Gardena", minutes_ago=20, location=Location.gardena)
    b = make_entry(db_session, name="B", minutes_ago=10)
    assert waitlist.position_in_line(db_session, a) == 1
    assert waitlist.position_in_line(db_session, b) == 2
