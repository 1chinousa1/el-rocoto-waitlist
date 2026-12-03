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


TWILIO_TIMEOUT_SECONDS = 10


class TwilioSender:
    """Sends real SMS through Twilio's REST API."""

    def __init__(self, account_sid: str, auth_token: str, from_number: str, client=None):
        if client is None:
            # Imported lazily so the app (and tests) run without the twilio extra installed.
            from twilio.http.http_client import TwilioHttpClient
            from twilio.rest import Client

            client = Client(
                account_sid,
                auth_token,
                http_client=TwilioHttpClient(timeout=TWILIO_TIMEOUT_SECONDS),
            )
        self.client = client
        self.from_number = from_number

    def send(self, to: str, body: str) -> None:
        msg = self.client.messages.create(to=to, from_=self.from_number, body=body)
        log.info("[Twilio] SMS to %s queued: sid=%s", mask_phone(to), getattr(msg, "sid", "?"))


def build_sender(settings: Settings) -> SmsSender:
    """TwilioSender when all three Twilio settings are present, otherwise FakeSender."""
    if settings.twilio_enabled:
        return TwilioSender(
            settings.twilio_account_sid,  # type: ignore[arg-type]
            settings.twilio_auth_token,  # type: ignore[arg-type]
            settings.twilio_from_number,  # type: ignore[arg-type]
        )
    return FakeSender()
