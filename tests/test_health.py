from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_health_returns_ok():
    client = TestClient(create_app())
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_twilio_disabled_without_creds():
    s = Settings(_env_file=None, twilio_account_sid=None, twilio_auth_token=None)
    assert s.twilio_enabled is False


def test_twilio_enabled_with_all_creds():
    s = Settings(
        _env_file=None,
        twilio_account_sid="ACtest",
        twilio_auth_token="token",
        twilio_from_number="+15555550100",
    )
    assert s.twilio_enabled is True
