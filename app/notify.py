"""Turns waitlist and reservation events into SMS messages.

Endpoints hand a Notifier call to FastAPI BackgroundTasks, so texts go out after the
response is sent and the host tablet never waits on Twilio. Every send is wrapped:
an SMS failure is logged and never reaches the caller.
"""

import logging
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache

from app import messages
from app.config import Settings, get_settings
from app.models import Location, Reservation, WaitlistEntry
from app.reservations import format_date, format_time, to_local
from app.sms import SmsSender, build_sender, mask_phone

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class SmsTarget:
    """Plain snapshot of a waitlist entry; safe to use after the DB session closes."""

    entry_id: int
    name: str
    phone: str
    location: Location
    quoted_wait_minutes: int
    cancel_token: str

    @classmethod
    def from_entry(cls, entry: WaitlistEntry) -> "SmsTarget":
        return cls(
            entry_id=entry.id,
            name=entry.name,
            phone=entry.phone,
            location=entry.location,
            quoted_wait_minutes=entry.quoted_wait_minutes,
            cancel_token=entry.cancel_token,
        )


@dataclass(frozen=True)
class ReservationSmsTarget:
    """Plain snapshot of a reservation."""

    reservation_id: int
    phone: str
    location: Location
    party_size: int
    reserved_for: datetime
    confirm_code: str
    cancel_token: str

    @classmethod
    def from_reservation(cls, res: Reservation) -> "ReservationSmsTarget":
        return cls(
            reservation_id=res.id,
            phone=res.phone,
            location=res.location,
            party_size=res.party_size,
            reserved_for=res.reserved_for,
            confirm_code=res.confirm_code,
            cancel_token=res.cancel_token,
        )

    @property
    def local_date(self) -> str:
        return format_date(to_local(self.reserved_for))

    @property
    def local_time(self) -> str:
        return format_time(to_local(self.reserved_for))


class Notifier:
    def __init__(
        self,
        sender: SmsSender,
        public_base_url: str,
        *,
        skip_events: frozenset[str] = frozenset(),
    ):
        self.sender = sender
        self.public_base_url = public_base_url
        # Events turned off in settings to save on SMS; logged but not sent.
        self.skip_events = skip_events

    def _send(self, event: str, ref: str, phone: str, body: str) -> bool:
        if event in self.skip_events:
            log.info("SMS skipped (turned off): event=%s %s", event, ref)
            return False
        try:
            self.sender.send(phone, body)
        except Exception:
            log.exception("SMS failed: event=%s %s to=%s", event, ref, mask_phone(phone))
            return False
        return True

    # --- waitlist ---

    def _waitlist(self, event: str, target: SmsTarget, body: str) -> bool:
        return self._send(event, f"entry_id={target.entry_id}", target.phone, body)

    def waitlist_joined(self, target: SmsTarget) -> bool:
        link = messages.cancel_link(self.public_base_url, target.cancel_token)
        body = messages.join_message(target.name, target.location, target.quoted_wait_minutes, link)
        return self._waitlist("join", target, body)

    def table_ready(self, target: SmsTarget) -> bool:
        return self._waitlist("ready", target, messages.ready_message(target.name))

    def no_show(self, target: SmsTarget) -> bool:
        return self._waitlist("no_show", target, messages.no_show_message(target.name))

    # --- reservations ---

    def _reservation(self, event: str, target: ReservationSmsTarget, body: str) -> bool:
        return self._send(event, f"reservation_id={target.reservation_id}", target.phone, body)

    def reservation_code(self, target: ReservationSmsTarget) -> bool:
        body = messages.reservation_code_message(
            target.confirm_code, target.party_size, target.local_date, target.local_time
        )
        return self._reservation("reservation_code", target, body)

    def reservation_confirmed(self, target: ReservationSmsTarget) -> bool:
        link = messages.reservation_cancel_link(self.public_base_url, target.cancel_token)
        body = messages.reservation_confirmed_message(
            target.location, target.party_size, target.local_date, target.local_time, link
        )
        return self._reservation("reservation_confirmed", target, body)

    def reservation_added_by_staff(self, target: ReservationSmsTarget) -> bool:
        # Same wording as the online confirmation. Its own event name so the low-cost
        # settings never skip it: staff asked for this text explicitly.
        link = messages.reservation_cancel_link(self.public_base_url, target.cancel_token)
        body = messages.reservation_confirmed_message(
            target.location, target.party_size, target.local_date, target.local_time, link
        )
        return self._reservation("reservation_staff", target, body)


def skipped_events(settings: Settings) -> frozenset[str]:
    """SMS events the settings turn off."""
    optional = {
        "join": settings.sms_waitlist_joined,
        "no_show": settings.sms_waitlist_no_show,
        "reservation_confirmed": settings.sms_reservation_confirmed,
    }
    return frozenset(event for event, enabled in optional.items() if not enabled)


@lru_cache
def get_notifier() -> Notifier:
    settings = get_settings()
    return Notifier(
        build_sender(settings), settings.public_base_url, skip_events=skipped_events(settings)
    )
