"""Small helpers for creating test data."""

from datetime import timedelta

from sqlalchemy.orm import Session

from app.models import Location, WaitlistEntry, WaitlistStatus
from app.timeutils import utcnow


def make_entry(
    db: Session,
    *,
    name: str = "Rosa",
    location: Location = Location.cerritos,
    status: WaitlistStatus = WaitlistStatus.waiting,
    minutes_ago: int = 0,
    party_size: int = 4,
    quoted_wait_minutes: int = 20,
) -> WaitlistEntry:
    entry = WaitlistEntry(
        name=name,
        phone="+15625551234",
        location=location,
        status=status,
        party_size=party_size,
        quoted_wait_minutes=quoted_wait_minutes,
        arrived_at=utcnow() - timedelta(minutes=minutes_ago),
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry
