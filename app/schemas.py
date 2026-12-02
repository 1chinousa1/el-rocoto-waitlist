"""Pydantic request/response schemas."""

from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.models import Location, WaitlistStatus
from app.phone import InvalidPhoneError, normalize_phone


class WaitlistCreate(BaseModel):
    location: Location
    name: str = Field(min_length=1, max_length=80)
    phone: str
    party_size: int = Field(ge=1, le=30)
    quoted_wait_minutes: int = Field(ge=0, le=240)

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
