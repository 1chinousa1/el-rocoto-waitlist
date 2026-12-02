"""ORM models."""

import enum
import secrets
from datetime import datetime

from sqlalchemy import DateTime, Enum, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.timeutils import utcnow


class Location(enum.StrEnum):
    cerritos = "cerritos"
    gardena = "gardena"

    @property
    def display_name(self) -> str:
        return self.value.capitalize()


class WaitlistStatus(enum.StrEnum):
    waiting = "waiting"
    seated = "seated"
    cancelled = "cancelled"
    no_show = "no_show"


def new_cancel_token() -> str:
    return secrets.token_urlsafe(16)


def _enum(cls: type[enum.Enum], name: str) -> Enum:
    # Stored as VARCHAR + CHECK constraint: portable and easy to extend in migrations.
    return Enum(
        cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=20,
        values_callable=lambda e: [m.value for m in e],
    )


class WaitlistEntry(Base):
    __tablename__ = "waitlist_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    location: Mapped[Location] = mapped_column(_enum(Location, "location"), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    phone: Mapped[str] = mapped_column(String(20), nullable=False)
    party_size: Mapped[int] = mapped_column(Integer, nullable=False)
    quoted_wait_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[WaitlistStatus] = mapped_column(
        _enum(WaitlistStatus, "waitlist_status"),
        nullable=False,
        default=WaitlistStatus.waiting,
    )
    cancel_token: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True, default=new_cancel_token
    )
    arrived_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    __table_args__ = (
        Index("ix_waitlist_location_status_arrived", "location", "status", "arrived_at"),
    )
