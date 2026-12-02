"""Customer-facing cancel flow, reached from the link in the join SMS.

Entries are looked up by cancel_token only, never by id, so a customer can only
act on their own spot. GET requests never change anything: SMS apps and link
previewers fetch links automatically, so cancelling needs an explicit POST.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app import waitlist
from app.db import get_db
from app.models import WaitlistEntry, WaitlistStatus
from app.templating import templates

router = APIRouter(prefix="/c", tags=["customer"], include_in_schema=False)

DbDep = Annotated[Session, Depends(get_db)]


def _render(request: Request, name: str, code: int = status.HTTP_200_OK, **ctx) -> HTMLResponse:
    return templates.TemplateResponse(request, name, ctx, status_code=code)


def _not_found(request: Request) -> HTMLResponse:
    return _render(request, "cancel/invalid.html", status.HTTP_404_NOT_FOUND)


def _inactive(request: Request, entry: WaitlistEntry) -> HTMLResponse:
    """The spot exists but is no longer waiting (seated, no-show, or already cancelled)."""
    if entry.status == WaitlistStatus.cancelled:
        return _render(request, "cancel/done.html", entry=entry)
    return _render(request, "cancel/inactive.html", entry=entry)


@router.get("/{token}", response_class=HTMLResponse)
def confirm_page(token: str, request: Request, db: DbDep):
    entry = waitlist.get_by_cancel_token(db, token)
    if entry is None:
        return _not_found(request)
    if entry.status != WaitlistStatus.waiting:
        return _inactive(request, entry)
    return _render(request, "cancel/confirm.html", entry=entry, token=token)


@router.post("/{token}", response_class=HTMLResponse)
def cancel(token: str, request: Request, db: DbDep):
    entry = waitlist.get_by_cancel_token(db, token)
    if entry is None:
        return _not_found(request)
    if entry.status != WaitlistStatus.waiting:
        # Double-submit or stale tab: show the matching page instead of an error.
        return _inactive(request, entry)
    waitlist.transition(db, entry, WaitlistStatus.cancelled)
    return _render(request, "cancel/done.html", entry=entry)


@router.get("/{token}/keep", response_class=HTMLResponse)
def keep_page(token: str, request: Request, db: DbDep):
    entry = waitlist.get_by_cancel_token(db, token)
    if entry is None:
        return _not_found(request)
    if entry.status != WaitlistStatus.waiting:
        return _inactive(request, entry)
    position = waitlist.position_in_line(db, entry)
    return _render(request, "cancel/keep.html", entry=entry, position=position)
