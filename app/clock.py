"""Current time as a FastAPI dependency, so tests can freeze or advance it."""

from datetime import datetime

from app.timeutils import utcnow


def get_now() -> datetime:
    return utcnow()
