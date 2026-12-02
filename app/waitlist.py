"""Waitlist domain logic (no HTTP here)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Location, WaitlistEntry, WaitlistStatus
from app.schemas import WaitlistCreate, WaitlistOut
from app.timeutils import minutes_waited


def create_entry(db: Session, data: WaitlistCreate) -> WaitlistEntry:
    entry = WaitlistEntry(**data.model_dump())
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def list_waiting(db: Session, location: Location | None = None) -> list[WaitlistEntry]:
    stmt = select(WaitlistEntry).where(WaitlistEntry.status == WaitlistStatus.waiting)
    if location is not None:
        stmt = stmt.where(WaitlistEntry.location == location)
    stmt = stmt.order_by(WaitlistEntry.arrived_at, WaitlistEntry.id)
    return list(db.scalars(stmt))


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
