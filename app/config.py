"""Application settings, loaded from environment variables (and an optional .env file)."""

from functools import lru_cache
from urllib.parse import urlparse

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql+psycopg://elrocoto:elrocoto@localhost:5432/elrocoto"
    public_base_url: str = "http://localhost:8000"

    twilio_account_sid: str | None = None
    twilio_auth_token: str | None = None
    twilio_from_number: str | None = None

    # Optional texts. Turn these off to cut the SMS bill: "your table is ready" and the
    # reservation code are always sent, because the app doesn't work without them.
    sms_waitlist_joined: bool = True  # "you're on the list" + cancel link
    sms_waitlist_no_show: bool = True  # "we released your table"
    sms_reservation_confirmed: bool = True  # "you're confirmed" + cancel link

    @field_validator("database_url")
    @classmethod
    def _use_psycopg_driver(cls, v: str) -> str:
        # Fly.io and Render hand out postgres:// URLs; SQLAlchemy needs the driver named.
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v.removeprefix(prefix)
        return v

    @field_validator("public_base_url")
    @classmethod
    def _strip_trailing_slash(cls, v: str) -> str:
        return v.rstrip("/")

    @field_validator("twilio_account_sid", "twilio_auth_token", "twilio_from_number")
    @classmethod
    def _blank_is_none(cls, v: str | None) -> str | None:
        # .env.example ships these as empty strings.
        return v.strip() or None if v is not None else None

    @property
    def twilio_enabled(self) -> bool:
        return bool(self.twilio_account_sid and self.twilio_auth_token and self.twilio_from_number)

    @property
    def public_base_url_is_local(self) -> bool:
        host = urlparse(self.public_base_url).hostname or ""
        return host in {"localhost", "127.0.0.1", "0.0.0.0"} or host.endswith(".local")


@lru_cache
def get_settings() -> Settings:
    return Settings()
