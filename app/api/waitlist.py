"""Staff JSON API for the waitlist."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app import waitlist
from app.db import get_db
from app.models import Location, WaitlistStatus
from app.schemas import WaitlistCreate, WaitlistOut

router = APIRouter(prefix="/api/waitlist", tags=["waitlist"])

DbDep = Annotated[Session, Depends(get_db)]


@router.get("", response_model=list[WaitlistOut])
def list_waitlist(db: DbDep, location: Annotated[Location | None, Query()] = None):
    return [waitlist.to_out(e) for e in waitlist.list_waiting(db, location)]


@router.post("", response_model=WaitlistOut, status_code=status.HTTP_201_CREATED)
def add_to_waitlist(data: WaitlistCreate, db: DbDep):
    entry = waitlist.create_entry(db, data)
    return waitlist.to_out(entry)


def _change_status(db: Session, entry_id: int, target: WaitlistStatus) -> WaitlistOut:
    entry = waitlist.get_entry(db, entry_id)
    if entry is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "waitlist entry not found")
    try:
        waitlist.transition(db, entry, target)
    except waitlist.InvalidTransitionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return waitlist.to_out(entry)


@router.put("/{entry_id}/seat", response_model=WaitlistOut)
def seat(entry_id: int, db: DbDep):
    return _change_status(db, entry_id, WaitlistStatus.seated)


@router.put("/{entry_id}/no-show", response_model=WaitlistOut)
def no_show(entry_id: int, db: DbDep):
    return _change_status(db, entry_id, WaitlistStatus.no_show)
