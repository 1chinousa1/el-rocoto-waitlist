import logging
from types import SimpleNamespace

import pytest

from app import main
from app.config import Settings
from app.sms import FakeSender, TwilioSender, build_sender

CREDS = {
    "twilio_account_sid": "ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
    "twilio_auth_token": "test-token",
    "twilio_from_number": "+15625550000",
}


def settings(**kw) -> Settings:
    return Settings(_env_file=None, **kw)


class FakeTwilioClient:
    """Stands in for twilio.rest.Client: records messages.create calls."""

    def __init__(self, fail: bool = False):
        self.calls: list[dict] = []
        self.fail = fail
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        if self.fail:
            raise RuntimeError("Twilio 21211: invalid 'To' number")
        self.calls.append(kwargs)
        return SimpleNamespace(sid="SM123")


# --- TwilioSender -----------------------------------------------------------


def test_twilio_sender_calls_messages_create(caplog):
    client = FakeTwilioClient()
    sender = TwilioSender("AC1", "tok", "+15625550000", client=client)
    with caplog.at_level(logging.INFO, logger="app.sms"):
        sender.send("+13105551234", "hello")
    assert client.calls == [{"to": "+13105551234", "from_": "+15625550000", "body": "hello"}]
    assert "sid=SM123" in caplog.text
    assert "+13105551234" not in caplog.text  # masked


def test_twilio_sender_raises_so_notifier_can_log():
    sender = TwilioSender("AC1", "tok", "+15625550000", client=FakeTwilioClient(fail=True))
    with pytest.raises(RuntimeError, match="21211"):
        sender.send("+13105551234", "hello")


def test_twilio_sender_builds_real_client_with_timeout():
    sender = TwilioSender("ACabc", "secret", "+15625550000")
    assert sender.client.username == "ACabc"
    assert sender.client.http_client.timeout == 10


# --- sender selection -------------------------------------------------------


def test_build_sender_uses_twilio_when_configured():
    assert isinstance(build_sender(settings(**CREDS)), TwilioSender)


@pytest.mark.parametrize("missing", list(CREDS))
def test_build_sender_falls_back_when_any_cred_missing(missing):
    partial = {k: v for k, v in CREDS.items() if k != missing}
    assert isinstance(build_sender(settings(**partial)), FakeSender)


def test_blank_twilio_values_count_as_missing():
    s = settings(twilio_account_sid=" ", twilio_auth_token="", twilio_from_number="")
    assert s.twilio_account_sid is None
    assert s.twilio_enabled is False


# --- config normalization ---------------------------------------------------


@pytest.mark.parametrize(
    "raw",
    [
        "postgres://u:p@db.internal:5432/app",
        "postgresql://u:p@db.internal:5432/app",
        "postgresql+psycopg://u:p@db.internal:5432/app",
    ],
)
def test_database_url_gets_psycopg_driver(raw):
    assert (
        settings(database_url=raw).database_url == "postgresql+psycopg://u:p@db.internal:5432/app"
    )


def test_sqlite_url_untouched():
    assert settings(database_url="sqlite:///x.db").database_url == "sqlite:///x.db"


def test_public_base_url_trailing_slash_removed():
    s = settings(public_base_url="https://waitlist.elrocoto.app/")
    assert s.public_base_url == "https://waitlist.elrocoto.app"


@pytest.mark.parametrize(
    "url,local",
    [
        ("http://localhost:8000", True),
        ("http://127.0.0.1:8001", True),
        ("https://waitlist.elrocoto.app", False),
        ("https://el-rocoto-waitlist.fly.dev", False),
    ],
)
def test_public_base_url_is_local(url, local):
    assert settings(public_base_url=url).public_base_url_is_local is local


# --- startup log ------------------------------------------------------------


@pytest.fixture
def use_settings(monkeypatch):
    def apply(s: Settings):
        monkeypatch.setattr(main, "get_settings", lambda: s)

    return apply


def test_startup_log_fake_sender(use_settings, caplog):
    use_settings(settings(public_base_url="http://localhost:8000"))
    with caplog.at_level(logging.INFO, logger="app.startup"):
        main.log_startup_config()
    assert "FakeSender" in caplog.text
    assert "WARNING" not in [r.levelname for r in caplog.records]


def test_startup_warns_when_real_sms_uses_local_links(use_settings, caplog):
    use_settings(settings(public_base_url="http://localhost:8000", **CREDS))
    with caplog.at_level(logging.INFO, logger="app.startup"):
        main.log_startup_config()
    assert "TwilioSender" in caplog.text
    assert any(r.levelname == "WARNING" for r in caplog.records)
    assert "test-token" not in caplog.text  # secrets never logged


def test_startup_ok_with_public_domain(use_settings, caplog):
    use_settings(settings(public_base_url="https://waitlist.elrocoto.app", **CREDS))
    with caplog.at_level(logging.INFO, logger="app.startup"):
        main.log_startup_config()
    assert not any(r.levelname == "WARNING" for r in caplog.records)
