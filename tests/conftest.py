"""Shared fixtures.

Tests run against TEST_DATABASE_URL when set (CI points it at a Postgres service container).
Otherwise they fall back to in-memory SQLite so `pytest` works with no services running.
"""

import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.clock import get_now
from app.config import Settings
from app.db import Base, get_db
from app.main import create_app
from app.notify import Notifier, get_notifier
from app.ratelimit import ReservationLimiters, get_reservation_limiters
from app.sms import FakeSender

# Tests must not pick up a developer's local .env (staff PIN, Twilio keys, ...).
Settings.model_config["env_file"] = None

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "sqlite+pysqlite:///:memory:")
TEST_PUBLIC_BASE_URL = "https://waitlist.test"


def assert_disposable(url: str) -> None:
    """Tests empty every table, so refuse any database not named *_test."""
    name = make_url(url).database or ""
    if not url.startswith("sqlite") and not name.endswith("_test"):
        raise pytest.UsageError(
            f"TEST_DATABASE_URL points at database {name!r}, and the tests wipe it. "
            "Use a database whose name ends in _test (see `make test-pg`)."
        )


assert_disposable(TEST_DATABASE_URL)


@pytest.fixture(scope="session")
def engine():
    if TEST_DATABASE_URL.startswith("sqlite"):
        eng = create_engine(
            TEST_DATABASE_URL,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
    else:
        eng = create_engine(TEST_DATABASE_URL)
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def db_session(engine) -> Iterator[Session]:
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        yield session
    # Clean slate for the next test.
    with factory() as session:
        for table in reversed(Base.metadata.sorted_tables):
            session.execute(delete(table))
        session.commit()


@pytest.fixture
def sms() -> FakeSender:
    """Spy: every SMS the app sends during a test lands in sms.sent."""
    return FakeSender()


@pytest.fixture
def notifier(sms) -> Notifier:
    return Notifier(sms, TEST_PUBLIC_BASE_URL)


class FakeClock:
    """Frozen 'now' for endpoints that depend on get_now. Move it with advance()."""

    def __init__(self, now: datetime):
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs) -> None:
        self.now += timedelta(**kwargs)


# Wednesday 2026-12-02, 10:00 AM in Los Angeles.
FROZEN_NOW = datetime(2026, 12, 2, 18, 0, tzinfo=UTC)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(FROZEN_NOW)


@pytest.fixture
def limiters() -> ReservationLimiters:
    """Fresh rate limiters per test so counts don't leak between tests."""
    return ReservationLimiters()


@pytest.fixture
def client(db_session, notifier, clock, limiters) -> Iterator[TestClient]:
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_notifier] = lambda: notifier
    app.dependency_overrides[get_now] = clock
    app.dependency_overrides[get_reservation_limiters] = lambda: limiters
    with TestClient(app) as c:
        yield c
