"""Online reservation domain logic (no HTTP here).

Flow: a guest submits the public form -> a *pending* reservation is created and a
6-digit code is texted -> the guest enters the code within 15 minutes -> *confirmed*.
Unconfirmed holds expire (become cancelled); too many wrong codes release the hold.
"""

import enum
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import restaurant
from app.models import Location, Reservation, ReservationStatus
from app.timeutils import as_utc

TZ = restaurant.TIMEZONE

ALLOWED_TRANSITIONS: dict[ReservationStatus, frozenset[ReservationStatus]] = {
    ReservationStatus.pending: frozenset(
        {ReservationStatus.confirmed, ReservationStatus.cancelled}
    ),
    ReservationStatus.confirmed: frozenset(
        {ReservationStatus.seated, ReservationStatus.cancelled, ReservationStatus.no_show}
    ),
    ReservationStatus.seated: frozenset(),
    ReservationStatus.cancelled: frozenset(),
    ReservationStatus.no_show: frozenset(),
}


class InvalidTransitionError(Exception):
    def __init__(self, current: ReservationStatus, target: ReservationStatus):
        self.current = current
        self.target = target
        super().__init__(f"cannot change status from {current.value} to {target.value}")


class BookingRuleError(ValueError):
    """A request that's well-formed but breaks a booking rule. Message is guest-facing."""

    def __init__(self, message: str, code: str):
        super().__init__(message)
        self.message = message
        self.code = code


# --- time helpers ---------------------------------------------------------------


def to_local(dt: datetime) -> datetime:
    return as_utc(dt).astimezone(TZ)


def local_to_utc(day: date, at: time) -> datetime:
    return datetime.combine(day, at, tzinfo=TZ).astimezone(UTC)


def today_local(now: datetime) -> date:
    return to_local(now).date()


def format_time(dt_local: datetime | time) -> str:
    """7:30 PM (portable: no %-I, which Windows lacks)."""
    hour12 = dt_local.hour % 12 or 12
    suffix = "AM" if dt_local.hour < 12 else "PM"
    return f"{hour12}:{dt_local.minute:02d} {suffix}"


def format_date(dt_local: datetime | date) -> str:
    """Sat, Dec 5"""
    return f"{dt_local:%a}, {dt_local:%b} {dt_local.day}"


def slots_for(location: Location, day: date) -> list[time]:
    """Bookable seating times on a given local date (ignores lead time)."""
    hours = restaurant.booking_window(location, day.weekday())
    if hours is None:
        return []
    first, last = hours
    slots = []
    t = datetime.combine(day, first)
    end = datetime.combine(day, last)
    while t <= end:
        slots.append(t.time())
        t += timedelta(minutes=restaurant.SLOT_MINUTES)
    return slots


# --- validation -----------------------------------------------------------------


def validate_booking(
    location: Location, day: date, at: time, party_size: int, now: datetime
) -> datetime:
    """Check the booking rules and return the seating time in UTC."""
    if party_size > restaurant.MAX_ONLINE_PARTY_SIZE:
        raise BookingRuleError(
            f"For parties larger than {restaurant.MAX_ONLINE_PARTY_SIZE}, please call the "
            "restaurant and we'll be happy to set you up.",
            "party_too_large",
        )

    today = today_local(now)
    if day < today:
        raise BookingRuleError("That date has already passed. Please pick another day.", "past")
    if day > today + timedelta(days=restaurant.MAX_DAYS_AHEAD):
        raise BookingRuleError(
            f"We take online reservations up to {restaurant.MAX_DAYS_AHEAD} days ahead.",
            "too_far",
        )

    hours = restaurant.booking_window(location, day.weekday())
    if hours is None:
        raise BookingRuleError(
            f"We don't take online reservations on {day:%A}s. Please pick another day.",
            "closed",
        )
    first, last = hours
    if not (first <= at <= last):
        raise BookingRuleError(
            f"Reservations are available from {format_time(first)} to {format_time(last)}.",
            "outside_hours",
        )
    if at.minute % restaurant.SLOT_MINUTES or at.second or at.microsecond:
        raise BookingRuleError(
            f"Please pick a time in {restaurant.SLOT_MINUTES}-minute steps.", "off_slot"
        )

    reserved_for = local_to_utc(day, at)
    if reserved_for < now + timedelta(minutes=restaurant.MIN_LEAD_MINUTES):
        raise BookingRuleError(
            f"Please pick a time at least {restaurant.MIN_LEAD_MINUTES} minutes from now.",
            "too_soon",
        )
    return reserved_for


STAFF_MAX_DAYS_AHEAD = 365


def validate_staff_booking(day: date, at: time, now: datetime) -> datetime:
    """Staff can book any time of day and any party size up to 30 (checked by the
    schema): they know the floor. Only a time that has passed, or a typo far in the
    future, is refused."""
    reserved_for = local_to_utc(day, at)
    if reserved_for < now:
        raise BookingRuleError("That time has already passed.", "past")
    if day > today_local(now) + timedelta(days=STAFF_MAX_DAYS_AHEAD):
        raise BookingRuleError("That date is more than a year away. Check the date.", "too_far")
    return reserved_for


# --- create / expire ------------------------------------------------------------


def new_confirm_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def create_pending(
    db: Session,
    *,
    location: Location,
    name: str,
    phone: str,
    party_size: int,
    reserved_for: datetime,
    now: datetime,
) -> Reservation:
    res = Reservation(
        location=location,
        name=name,
        phone=phone,
        party_size=party_size,
        reserved_for=reserved_for,
        status=ReservationStatus.pending,
        confirm_code=new_confirm_code(),
        confirm_expires_at=now + timedelta(minutes=restaurant.CONFIRM_CODE_TTL_MINUTES),
        confirm_attempts=0,
    )
    db.add(res)
    db.commit()
    db.refresh(res)
    return res


def create_confirmed(
    db: Session,
    *,
    location: Location,
    name: str,
    phone: str,
    party_size: int,
    reserved_for: datetime,
    now: datetime,
) -> Reservation:
    """A staff booking: confirmed straight away. The code columns are required by the
    table but never used for it (the hold is already confirmed)."""
    res = Reservation(
        location=location,
        name=name,
        phone=phone,
        party_size=party_size,
        reserved_for=reserved_for,
        status=ReservationStatus.confirmed,
        confirm_code=new_confirm_code(),
        confirm_expires_at=now,
        confirm_attempts=0,
    )
    db.add(res)
    db.commit()
    db.refresh(res)
    return res


def expire_stale_pending(db: Session, now: datetime) -> int:
    """Release holds whose code was never entered. Run opportunistically; cheap."""
    result = db.execute(
        update(Reservation)
        .where(
            Reservation.status == ReservationStatus.pending,
            Reservation.confirm_expires_at < now,
        )
        .values(status=ReservationStatus.cancelled, updated_at=now)
    )
    db.commit()
    return result.rowcount or 0


def get_by_token(db: Session, token: str) -> Reservation | None:
    return db.scalars(select(Reservation).where(Reservation.cancel_token == token)).first()


def get_reservation(db: Session, res_id: int) -> Reservation | None:
    return db.get(Reservation, res_id)


# --- verify ---------------------------------------------------------------------


class VerifyOutcome(enum.Enum):
    confirmed = "confirmed"
    already_confirmed = "already_confirmed"
    wrong_code = "wrong_code"
    locked = "locked"  # too many wrong codes; hold released
    expired = "expired"
    inactive = "inactive"  # cancelled / seated / no-show


@dataclass
class VerifyResult:
    outcome: VerifyOutcome
    attempts_left: int = 0


def is_expired(res: Reservation, now: datetime) -> bool:
    return as_utc(res.confirm_expires_at) < now


def verify_code(db: Session, res: Reservation, code: str, now: datetime) -> VerifyResult:
    if res.status == ReservationStatus.confirmed:
        return VerifyResult(VerifyOutcome.already_confirmed)
    if res.status != ReservationStatus.pending:
        return VerifyResult(VerifyOutcome.inactive)
    if is_expired(res, now):
        transition(db, res, ReservationStatus.cancelled)
        return VerifyResult(VerifyOutcome.expired)

    if hmac.compare_digest(code.strip(), res.confirm_code):
        transition(db, res, ReservationStatus.confirmed)
        return VerifyResult(VerifyOutcome.confirmed)

    res.confirm_attempts += 1
    left = restaurant.MAX_CODE_ATTEMPTS - res.confirm_attempts
    if left <= 0:
        res.status = ReservationStatus.cancelled
        db.commit()
        return VerifyResult(VerifyOutcome.locked)
    db.commit()
    return VerifyResult(VerifyOutcome.wrong_code, attempts_left=left)


# --- staff ----------------------------------------------------------------------


def can_transition(current: ReservationStatus, target: ReservationStatus) -> bool:
    return target in ALLOWED_TRANSITIONS[current]


def transition(db: Session, res: Reservation, target: ReservationStatus) -> Reservation:
    if not can_transition(res.status, target):
        raise InvalidTransitionError(res.status, target)
    res.status = target
    db.commit()
    db.refresh(res)
    return res


def list_confirmed_for_day(
    db: Session, day: date, location: Location | None = None
) -> list[Reservation]:
    start = local_to_utc(day, time.min)
    end = local_to_utc(day + timedelta(days=1), time.min)
    stmt = select(Reservation).where(
        Reservation.status == ReservationStatus.confirmed,
        Reservation.reserved_for >= start,
        Reservation.reserved_for < end,
    )
    if location is not None:
        stmt = stmt.where(Reservation.location == location)
    return list(db.scalars(stmt.order_by(Reservation.reserved_for, Reservation.id)))
