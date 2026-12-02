"""Shared fixtures.

Tests run against TEST_DATABASE_URL when set (CI points it at a Postgres service container).
Otherwise they fall back to in-memory SQLite so `pytest` works with no services running.
"""

import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.db import Base, get_db
from app.main import create_app
from app.notify import Notifier, get_notifier
from app.sms import FakeSender

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "sqlite+pysqlite:///:memory:")
TEST_PUBLIC_BASE_URL = "https://waitlist.test"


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


@pytest.fixture
def client(db_session, notifier) -> Iterator[TestClient]:
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_notifier] = lambda: notifier
    with TestClient(app) as c:
        yield c
