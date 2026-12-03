"""Pydantic request/response schemas."""

from datetime import date, datetime, time

from pydantic import BaseModel, Field, field_validator

from app.models import Location, ReservationStatus, WaitlistStatus
from app.phone import InvalidPhoneError, normalize_phone


class _GuestFields(BaseModel):
    """Name + phone validation shared by waitlist and reservations."""

    name: str = Field(min_length=1, max_length=80)
    phone: str

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("name must not be blank")
        return v

    @field_validator("phone")
    @classmethod
    def _normalize_phone(cls, v: str) -> str:
        try:
            return normalize_phone(v)
        except InvalidPhoneError as exc:
            raise ValueError(str(exc)) from exc


class WaitlistCreate(_GuestFields):
    location: Location
    party_size: int = Field(ge=1, le=30)
    quoted_wait_minutes: int = Field(ge=0, le=240)


class WaitlistOut(BaseModel):
    """Staff-facing view of an entry. Deliberately omits cancel_token."""

    id: int
    location: Location
    name: str
    phone: str
    party_size: int
    quoted_wait_minutes: int
    status: WaitlistStatus
    arrived_at: datetime
    updated_at: datetime
    minutes_waited: int
    over_quote: bool


# --- reservations -----------------------------------------------------------------


class ReservationCreate(_GuestFields):
    location: Location
    # Local restaurant date/time (America/Los_Angeles), as picked in the form.
    date: date
    time: time
    # Upper bound is a sanity cap; the "please call" limit is a booking rule.
    party_size: int = Field(ge=1, le=100)


class StaffReservationCreate(_GuestFields):
    """Booked by staff at the host stand (e.g. a phone call): no code step."""

    location: Location
    date: date
    time: time
    party_size: int = Field(ge=1, le=30)
    # True: text the guest the confirmation with their cancel link. False: just save it.
    send_text: bool


class ReservationCreated(BaseModel):
    token: str
    verify_url: str
    expires_at: datetime


class VerifyRequest(BaseModel):
    code: str = Field(min_length=1, max_length=12)


class VerifyResponse(BaseModel):
    status: ReservationStatus
    message: str


class ReservationOut(BaseModel):
    """Staff view. Omits the confirm code and cancel token."""

    id: int
    location: Location
    name: str
    phone: str
    party_size: int
    status: ReservationStatus
    reserved_for: datetime
    local_date: str  # "Sat, Dec 5"
    local_time: str
    minutes_late: int
