"""Reservation JSON API.

Public (the /reserve pages call these): create a pending reservation, verify its code.
Staff (the /host dashboard): add a confirmed reservation (e.g. taken by phone), list a
day's confirmed reservations, seat, no-show.
"""

from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app import reservations as res_logic
from app.auth import require_staff
from app.clock import get_now
from app.db import get_db
from app.models import Location, Reservation, ReservationStatus
from app.notify import Notifier, ReservationSmsTarget, get_notifier
from app.ratelimit import ReservationLimiters, get_reservation_limiters
from app.schemas import (
    ReservationCreate,
    ReservationCreated,
    ReservationOut,
    StaffReservationCreate,
    VerifyRequest,
    VerifyResponse,
)
from app.timeutils import as_utc

router = APIRouter(prefix="/api/reservations", tags=["reservations"])

DbDep = Annotated[Session, Depends(get_db)]
NowDep = Annotated[datetime, Depends(get_now)]
NotifierDep = Annotated[Notifier, Depends(get_notifier)]
LimitersDep = Annotated[ReservationLimiters, Depends(get_reservation_limiters)]

Outcome = res_logic.VerifyOutcome


def client_ip(request: Request) -> str:
    # uvicorn --proxy-headers already resolves X-Forwarded-For into request.client.
    return request.client.host if request.client else "unknown"


def to_out(res: Reservation, now: datetime) -> ReservationOut:
    late = int((now - as_utc(res.reserved_for)).total_seconds() // 60)
    return ReservationOut(
        id=res.id,
        location=res.location,
        name=res.name,
        phone=res.phone,
        party_size=res.party_size,
        status=res.status,
        reserved_for=as_utc(res.reserved_for),
        local_date=res_logic.format_date(res_logic.to_local(res.reserved_for)),
        local_time=res_logic.format_time(res_logic.to_local(res.reserved_for)),
        minutes_late=max(0, late),
    )


# --- public -----------------------------------------------------------------------


@router.post("", response_model=ReservationCreated, status_code=status.HTTP_201_CREATED)
def create_reservation(
    data: ReservationCreate,
    request: Request,
    db: DbDep,
    now: NowDep,
    notifier: NotifierDep,
    limiters: LimitersDep,
    background: BackgroundTasks,
):
    try:
        reserved_for = res_logic.validate_booking(
            data.location, data.date, data.time, data.party_size, now
        )
    except res_logic.BookingRuleError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, exc.message) from exc

    # Count only well-formed attempts, per phone and per IP, before creating a hold.
    if not limiters.allow(data.phone, client_ip(request)):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many reservation attempts. Please try again later or call the restaurant.",
        )

    res_logic.expire_stale_pending(db, now)
    res = res_logic.create_pending(
        db,
        location=data.location,
        name=data.name,
        phone=data.phone,
        party_size=data.party_size,
        reserved_for=reserved_for,
        now=now,
    )
    background.add_task(notifier.reservation_code, ReservationSmsTarget.from_reservation(res))
    return ReservationCreated(
        token=res.cancel_token,
        verify_url=f"/reserve/verify/{res.cancel_token}",
        expires_at=as_utc(res.confirm_expires_at),
    )


_VERIFY_ERRORS: dict[Outcome, tuple[int, str]] = {
    Outcome.expired: (
        status.HTTP_410_GONE,
        "That code has expired, so we released the hold. Please book again.",
    ),
    Outcome.locked: (
        status.HTTP_429_TOO_MANY_REQUESTS,
        "Too many incorrect codes, so we released the hold. Please book again.",
    ),
    Outcome.inactive: (
        status.HTTP_409_CONFLICT,
        "This reservation is no longer active. Please book again.",
    ),
}


@router.post("/{token}/verify", response_model=VerifyResponse)
def verify_reservation(
    token: str,
    body: VerifyRequest,
    db: DbDep,
    now: NowDep,
    notifier: NotifierDep,
    background: BackgroundTasks,
):
    res = res_logic.get_by_token(db, token)
    if res is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "We couldn't find that reservation.")

    result = res_logic.verify_code(db, res, body.code, now)
    if result.outcome == Outcome.confirmed:
        background.add_task(
            notifier.reservation_confirmed, ReservationSmsTarget.from_reservation(res)
        )
        return VerifyResponse(status=res.status, message="Your table is confirmed!")
    if result.outcome == Outcome.already_confirmed:
        return VerifyResponse(status=res.status, message="Your table is already confirmed.")
    if result.outcome == Outcome.wrong_code:
        left = result.attempts_left
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"That code doesn't match. {left} {'try' if left == 1 else 'tries'} left.",
        )
    code, message = _VERIFY_ERRORS[result.outcome]
    raise HTTPException(code, message)


# --- staff ------------------------------------------------------------------------


StaffOnly = [Depends(require_staff)]


@router.post(
    "/staff",
    response_model=ReservationOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=StaffOnly,
)
def staff_create_reservation(
    data: StaffReservationCreate,
    db: DbDep,
    now: NowDep,
    notifier: NotifierDep,
    background: BackgroundTasks,
):
    """Confirmed at once (staff took it themselves). Texts the guest only if asked."""
    try:
        reserved_for = res_logic.validate_staff_booking(data.date, data.time, now)
    except res_logic.BookingRuleError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, exc.message) from exc
    res = res_logic.create_confirmed(
        db,
        location=data.location,
        name=data.name,
        phone=data.phone,
        party_size=data.party_size,
        reserved_for=reserved_for,
        now=now,
    )
    if data.send_text:
        background.add_task(
            notifier.reservation_added_by_staff, ReservationSmsTarget.from_reservation(res)
        )
    return to_out(res, now)


@router.get("", response_model=list[ReservationOut], dependencies=StaffOnly)
def list_reservations(
    db: DbDep,
    now: NowDep,
    location: Annotated[Location | None, Query()] = None,
    day: Annotated[date | None, Query(alias="date")] = None,
):
    """Confirmed reservations for one local day (default: today), earliest first."""
    res_logic.expire_stale_pending(db, now)
    day = day or res_logic.today_local(now)
    return [to_out(r, now) for r in res_logic.list_confirmed_for_day(db, day, location)]


def _change_status(db: Session, res_id: int, target: ReservationStatus, now: datetime):
    res = res_logic.get_reservation(db, res_id)
    if res is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "reservation not found")
    try:
        res_logic.transition(db, res, target)
    except res_logic.InvalidTransitionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return to_out(res, now)


@router.put("/{res_id}/seat", response_model=ReservationOut, dependencies=StaffOnly)
def seat_reservation(res_id: int, db: DbDep, now: NowDep):
    return _change_status(db, res_id, ReservationStatus.seated, now)


@router.put("/{res_id}/no-show", response_model=ReservationOut, dependencies=StaffOnly)
def no_show_reservation(res_id: int, db: DbDep, now: NowDep):
    return _change_status(db, res_id, ReservationStatus.no_show, now)
