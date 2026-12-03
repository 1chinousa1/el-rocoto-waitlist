import logging

import pytest

from app import messages
from app.config import Settings
from app.models import Location
from app.notify import Notifier, SmsTarget, get_notifier
from app.sms import FakeSender, SentMessage, build_sender, mask_phone

TARGET = SmsTarget(
    entry_id=7,
    name="Rosa",
    phone="+15625551234",
    location=Location.gardena,
    quoted_wait_minutes=25,
    cancel_token="tok123",
)


class ExplodingSender:
    def send(self, to: str, body: str) -> None:
        raise RuntimeError("twilio is down")


# --- wording (exact strings from the spec) --------------------------------


def test_join_message_wording():
    assert messages.join_message("Rosa", Location.cerritos, 20, "https://x/c/t") == (
        "Hi Rosa! You're on the waitlist at El Rocoto (Cerritos). "
        "Estimated wait ~20 min. Need to cancel? Tap: https://x/c/t"
    )


def test_ready_message_wording():
    assert messages.ready_message("Rosa") == (
        "Hi Rosa, please come to the front of the host stand — your table should be ready shortly."
    )


def test_no_show_message_wording():
    assert messages.no_show_message("Rosa") == (
        "Hi Rosa, we released your table since we couldn't reach you. "
        "If you're still here, please check with the host stand."
    )


@pytest.mark.parametrize(
    "base", ["https://waitlist.elrocoto.app", "https://waitlist.elrocoto.app/"]
)
def test_cancel_link_handles_trailing_slash(base):
    assert messages.cancel_link(base, "abc") == "https://waitlist.elrocoto.app/c/abc"


# --- senders --------------------------------------------------------------


def test_fake_sender_records_and_logs(caplog):
    sender = FakeSender()
    with caplog.at_level(logging.INFO, logger="app.sms"):
        sender.send("+15625551234", "hello")
    assert sender.sent == [SentMessage(to="+15625551234", body="hello")]
    assert "[FakeSender] SMS to +1562***1234: hello" in caplog.text
    assert "+15625551234" not in caplog.text


@pytest.mark.parametrize(
    "phone,masked",
    [("+15625551234", "+1562***1234"), ("+5112345678", "+5112***5678"), ("+1", "***")],
)
def test_mask_phone(phone, masked):
    assert mask_phone(phone) == masked


def test_build_sender_without_twilio_is_fake():
    assert isinstance(build_sender(Settings(_env_file=None)), FakeSender)


def test_get_notifier_uses_settings():
    get_notifier.cache_clear()
    try:
        n = get_notifier()
        assert isinstance(n.sender, FakeSender)
        assert n.public_base_url
    finally:
        get_notifier.cache_clear()


# --- notifier -------------------------------------------------------------


def test_notifier_join_includes_cancel_link():
    sender = FakeSender()
    assert Notifier(sender, "https://w.test/").waitlist_joined(TARGET) is True
    [msg] = sender.sent
    assert msg.to == "+15625551234"
    assert msg.body.startswith("Hi Rosa! You're on the waitlist at El Rocoto (Gardena).")
    assert "~25 min" in msg.body
    assert msg.body.endswith("Tap: https://w.test/c/tok123")


@pytest.mark.parametrize("method", ["waitlist_joined", "table_ready", "no_show"])
def test_notifier_swallows_and_logs_failures(method, caplog):
    notifier = Notifier(ExplodingSender(), "https://w.test")
    with caplog.at_level(logging.ERROR, logger="app.notify"):
        assert getattr(notifier, method)(TARGET) is False
    assert "SMS failed" in caplog.text
    assert "entry_id=7" in caplog.text
    assert "+1562***1234" in caplog.text
    assert "twilio is down" in caplog.text  # traceback is kept for debugging


# --- optional texts turned off -----------------------------------------------


def test_skipped_events_from_settings():
    from app.config import Settings
    from app.notify import skipped_events

    assert skipped_events(Settings()) == frozenset()
    cheap = Settings(
        sms_waitlist_joined=False, sms_waitlist_no_show=False, sms_reservation_confirmed=False
    )
    assert skipped_events(cheap) == {"join", "no_show", "reservation_confirmed"}


def test_get_notifier_reads_skip_settings(monkeypatch):
    from app.config import get_settings

    monkeypatch.setenv("SMS_WAITLIST_JOINED", "false")
    get_settings.cache_clear()
    get_notifier.cache_clear()
    try:
        assert get_notifier().skip_events == {"join"}
    finally:
        get_settings.cache_clear()
        get_notifier.cache_clear()


def test_skipped_event_is_logged_not_sent(caplog):
    sender = FakeSender()
    notifier = Notifier(sender, "https://w.test", skip_events=frozenset({"join", "no_show"}))
    with caplog.at_level(logging.INFO, logger="app.notify"):
        assert notifier.waitlist_joined(TARGET) is False
        assert notifier.no_show(TARGET) is False
        assert notifier.table_ready(TARGET) is True  # never optional
    assert [m.body for m in sender.sent] == [sender.sent[0].body]
    assert sender.sent[0].body.startswith("Hi Rosa, please come to the front")
    assert "SMS skipped (turned off): event=join entry_id=7" in caplog.text
