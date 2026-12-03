"""Customer-facing reservation pages: the booking form, code entry, and cancel.

The marketing website links to GET /reserve. Like the waitlist cancel flow, pages
look reservations up by token only, and GET requests never change anything.
"""

from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app import reservations as res_logic
from app import restaurant
from app.clock import get_now
from app.db import get_db
from app.models import Location, Reservation, ReservationStatus
from app.notify import Notifier, get_notifier
from app.templating import templates

router = APIRouter(tags=["customer"], include_in_schema=False)

DbDep = Annotated[Session, Depends(get_db)]
NowDep = Annotated[datetime, Depends(get_now)]
NotifierDep = Annotated[Notifier, Depends(get_notifier)]


def _render(request: Request, name: str, code: int = status.HTTP_200_OK, **ctx) -> HTMLResponse:
    return templates.TemplateResponse(request, name, ctx, status_code=code)


def _when(res: Reservation) -> dict[str, str]:
    local = res_logic.to_local(res.reserved_for)
    return {"date": res_logic.format_date(local), "time": res_logic.format_time(local)}


def _not_found(request: Request) -> HTMLResponse:
    return _render(request, "reserve/invalid.html", status.HTTP_404_NOT_FOUND)


# --- booking form -------------------------------------------------------------------


@router.get("/reserve", response_class=HTMLResponse)
def reserve_form(
    request: Request, now: NowDep, location: Annotated[Location | None, Query()] = None
):
    today = res_logic.today_local(now)
    # {location: {weekday: [first, last bookable time]}}
    hours = {
        loc.value: {
            str(weekday): [t.strftime("%H:%M") for t in restaurant.booking_window(loc, weekday)]
            for weekday in restaurant.OPENING_HOURS[loc]
        }
        for loc in Location
    }
    return _render(
        request,
        "reserve/form.html",
        locations=list(Location),
        selected_location=location.value if location else None,
        rules={
            # Python weekday numbers (Mon=0); the page's JS converts.
            "hours": hours,
            "slotMinutes": restaurant.SLOT_MINUTES,
            "minLeadMinutes": restaurant.MIN_LEAD_MINUTES,
            "maxParty": restaurant.MAX_ONLINE_PARTY_SIZE,
            "today": today.isoformat(),
            "nowLocal": res_logic.to_local(now).strftime("%H:%M"),
        },
        min_date=today.isoformat(),
        max_date=(today + timedelta(days=restaurant.MAX_DAYS_AHEAD)).isoformat(),
        max_party=restaurant.MAX_ONLINE_PARTY_SIZE,
    )


# --- code entry -----------------------------------------------------------------------


@router.get("/reserve/verify/{token}", response_class=HTMLResponse)
def verify_page(token: str, request: Request, db: DbDep, now: NowDep, notifier: NotifierDep):
    res = res_logic.get_by_token(db, token)
    if res is None:
        return _not_found(request)

    if res.status == ReservationStatus.pending and res_logic.is_expired(res, now):
        state = "expired"
    elif res.status == ReservationStatus.pending:
        state = "enter_code"
    elif res.status == ReservationStatus.confirmed:
        state = "confirmed"
    else:
        state = "inactive"
    return _render(
        request,
        "reserve/verify.html",
        res=res,
        token=token,
        state=state,
        ttl_minutes=restaurant.CONFIRM_CODE_TTL_MINUTES,
        phone_last4=res.phone[-4:],
        confirmation_texted="reservation_confirmed" not in notifier.skip_events,
        **_when(res),
    )


# --- cancel ---------------------------------------------------------------------------

_CANCELLABLE = {ReservationStatus.pending, ReservationStatus.confirmed}


@router.get("/r/{token}", response_class=HTMLResponse)
def cancel_page(token: str, request: Request, db: DbDep):
    res = res_logic.get_by_token(db, token)
    if res is None:
        return _not_found(request)
    if res.status == ReservationStatus.cancelled:
        return _render(request, "reserve/cancel_done.html", res=res, **_when(res))
    if res.status not in _CANCELLABLE:
        return _render(request, "reserve/inactive.html", res=res, **_when(res))
    return _render(request, "reserve/cancel_confirm.html", res=res, token=token, **_when(res))


@router.post("/r/{token}", response_class=HTMLResponse)
def cancel(token: str, request: Request, db: DbDep):
    res = res_logic.get_by_token(db, token)
    if res is None:
        return _not_found(request)
    if res.status == ReservationStatus.cancelled:
        return _render(request, "reserve/cancel_done.html", res=res, **_when(res))
    if res.status not in _CANCELLABLE:
        return _render(request, "reserve/inactive.html", res=res, **_when(res))
    res_logic.transition(db, res, ReservationStatus.cancelled)
    return _render(request, "reserve/cancel_done.html", res=res, **_when(res))
