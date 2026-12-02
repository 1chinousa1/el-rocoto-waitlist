"""Waitlist domain logic (no HTTP here)."""

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import Location, WaitlistEntry, WaitlistStatus
from app.schemas import WaitlistCreate, WaitlistOut
from app.timeutils import minutes_waited

# Only a waiting party can move; every other status is final. Rows are never deleted.
ALLOWED_TRANSITIONS: dict[WaitlistStatus, frozenset[WaitlistStatus]] = {
    WaitlistStatus.waiting: frozenset(
        {WaitlistStatus.seated, WaitlistStatus.cancelled, WaitlistStatus.no_show}
    ),
    WaitlistStatus.seated: frozenset(),
    WaitlistStatus.cancelled: frozenset(),
    WaitlistStatus.no_show: frozenset(),
}


class InvalidTransitionError(Exception):
    def __init__(self, current: WaitlistStatus, target: WaitlistStatus):
        self.current = current
        self.target = target
        super().__init__(f"cannot change status from {current.value} to {target.value}")


def can_transition(current: WaitlistStatus, target: WaitlistStatus) -> bool:
    return target in ALLOWED_TRANSITIONS[current]


def transition(db: Session, entry: WaitlistEntry, target: WaitlistStatus) -> WaitlistEntry:
    if not can_transition(entry.status, target):
        raise InvalidTransitionError(entry.status, target)
    entry.status = target
    db.commit()
    db.refresh(entry)
    return entry


def create_entry(db: Session, data: WaitlistCreate) -> WaitlistEntry:
    entry = WaitlistEntry(**data.model_dump())
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def get_entry(db: Session, entry_id: int) -> WaitlistEntry | None:
    return db.get(WaitlistEntry, entry_id)


def get_by_cancel_token(db: Session, token: str) -> WaitlistEntry | None:
    return db.scalars(select(WaitlistEntry).where(WaitlistEntry.cancel_token == token)).first()


def list_waiting(db: Session, location: Location | None = None) -> list[WaitlistEntry]:
    stmt = select(WaitlistEntry).where(WaitlistEntry.status == WaitlistStatus.waiting)
    if location is not None:
        stmt = stmt.where(WaitlistEntry.location == location)
    stmt = stmt.order_by(WaitlistEntry.arrived_at, WaitlistEntry.id)
    return list(db.scalars(stmt))


def position_in_line(db: Session, entry: WaitlistEntry) -> int:
    """1-based place among waiting parties at the same location (same order as the host list)."""
    ahead = db.scalar(
        select(func.count())
        .select_from(WaitlistEntry)
        .where(
            WaitlistEntry.location == entry.location,
            WaitlistEntry.status == WaitlistStatus.waiting,
            or_(
                WaitlistEntry.arrived_at < entry.arrived_at,
                (WaitlistEntry.arrived_at == entry.arrived_at) & (WaitlistEntry.id < entry.id),
            ),
        )
    )
    return (ahead or 0) + 1


def to_out(entry: WaitlistEntry) -> WaitlistOut:
    waited = minutes_waited(entry.arrived_at)
    return WaitlistOut(
        id=entry.id,
        location=entry.location,
        name=entry.name,
        phone=entry.phone,
        party_size=entry.party_size,
        quoted_wait_minutes=entry.quoted_wait_minutes,
        status=entry.status,
        arrived_at=entry.arrived_at,
        updated_at=entry.updated_at,
        minutes_waited=waited,
        over_quote=waited > entry.quoted_wait_minutes,
    )
