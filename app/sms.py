"""SMS sending behind a small interface, so the rest of the app never touches a vendor SDK."""

import logging
from dataclasses import dataclass, field
from typing import Protocol

from app.config import Settings

log = logging.getLogger(__name__)


class SmsSender(Protocol):
    def send(self, to: str, body: str) -> None:
        """Send one text message. Raise on failure; callers decide how to handle it."""


def mask_phone(phone: str) -> str:
    """+15625551234 -> +1562***1234. Keeps logs useful without storing full numbers."""
    if len(phone) <= 8:
        return "***"
    return f"{phone[:5]}***{phone[-4:]}"


@dataclass
class SentMessage:
    to: str
    body: str


@dataclass
class FakeSender:
    """Logs messages instead of sending them. Used in tests and when Twilio isn't configured.

    Also records what it sent, so tests can use it as a spy.
    """

    sent: list[SentMessage] = field(default_factory=list)

    def send(self, to: str, body: str) -> None:
        self.sent.append(SentMessage(to=to, body=body))
        log.info("[FakeSender] SMS to %s: %s", mask_phone(to), body)


def build_sender(settings: Settings) -> SmsSender:
    """Pick the sender from config. TwilioSender is added in a later step."""
    return FakeSender()
