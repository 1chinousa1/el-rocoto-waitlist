"""Staff JSON API for the waitlist."""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app import waitlist
from app.auth import require_staff
from app.db import get_db
from app.models import Location, WaitlistStatus
from app.notify import Notifier, SmsTarget, get_notifier
from app.schemas import WaitlistCreate, WaitlistOut

# Every waitlist endpoint is staff-only (the host stand).
router = APIRouter(prefix="/api/waitlist", tags=["waitlist"], dependencies=[Depends(require_staff)])

DbDep = Annotated[Session, Depends(get_db)]
NotifierDep = Annotated[Notifier, Depends(get_notifier)]


@router.get("", response_model=list[WaitlistOut])
def list_waitlist(db: DbDep, location: Annotated[Location | None, Query()] = None):
    return [waitlist.to_out(e) for e in waitlist.list_waiting(db, location)]


@router.post("", response_model=WaitlistOut, status_code=status.HTTP_201_CREATED)
def add_to_waitlist(
    data: WaitlistCreate, db: DbDep, notifier: NotifierDep, background: BackgroundTasks
):
    entry = waitlist.create_entry(db, data)
    background.add_task(notifier.waitlist_joined, SmsTarget.from_entry(entry))
    return waitlist.to_out(entry)


def _change_status(
    db: Session,
    entry_id: int,
    target: WaitlistStatus,
    background: BackgroundTasks,
    notify: Callable[[SmsTarget], bool],
) -> WaitlistOut:
    entry = waitlist.get_entry(db, entry_id)
    if entry is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "waitlist entry not found")
    try:
        waitlist.transition(db, entry, target)
    except waitlist.InvalidTransitionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    # Only text after the status change is committed.
    background.add_task(notify, SmsTarget.from_entry(entry))
    return waitlist.to_out(entry)


@router.put("/{entry_id}/seat", response_model=WaitlistOut)
def seat(entry_id: int, db: DbDep, notifier: NotifierDep, background: BackgroundTasks):
    return _change_status(db, entry_id, WaitlistStatus.seated, background, notifier.table_ready)


@router.put("/{entry_id}/no-show", response_model=WaitlistOut)
def no_show(entry_id: int, db: DbDep, notifier: NotifierDep, background: BackgroundTasks):
    return _change_status(db, entry_id, WaitlistStatus.no_show, background, notifier.no_show)
