"""Turns waitlist events into SMS messages.

Endpoints hand a Notifier call to FastAPI BackgroundTasks, so texts go out after the
response is sent and the host tablet never waits on Twilio. Every send is wrapped:
an SMS failure is logged and never reaches the caller.
"""

import logging
from dataclasses import dataclass
from functools import lru_cache

from app import messages
from app.config import get_settings
from app.models import Location, WaitlistEntry
from app.sms import SmsSender, build_sender, mask_phone

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class SmsTarget:
    """Plain snapshot of what a message needs; safe to use after the DB session closes."""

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


class Notifier:
    def __init__(self, sender: SmsSender, public_base_url: str):
        self.sender = sender
        self.public_base_url = public_base_url

    def _send(self, event: str, target: SmsTarget, body: str) -> bool:
        try:
            self.sender.send(target.phone, body)
        except Exception:
            log.exception(
                "SMS failed: event=%s entry_id=%s to=%s",
                event,
                target.entry_id,
                mask_phone(target.phone),
            )
            return False
        return True

    def waitlist_joined(self, target: SmsTarget) -> bool:
        link = messages.cancel_link(self.public_base_url, target.cancel_token)
        body = messages.join_message(target.name, target.location, target.quoted_wait_minutes, link)
        return self._send("join", target, body)

    def table_ready(self, target: SmsTarget) -> bool:
        return self._send("ready", target, messages.ready_message(target.name))

    def no_show(self, target: SmsTarget) -> bool:
        return self._send("no_show", target, messages.no_show_message(target.name))


@lru_cache
def get_notifier() -> Notifier:
    settings = get_settings()
    return Notifier(build_sender(settings), settings.public_base_url)
