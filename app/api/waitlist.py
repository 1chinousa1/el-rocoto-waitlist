"""Staff JSON API for the waitlist."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app import waitlist
from app.db import get_db
from app.models import Location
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
