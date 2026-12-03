"""FastAPI application entrypoint."""

import logging
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import reservations as reservations_api
from app.api import waitlist as waitlist_api
from app.config import get_settings
from app.notify import skipped_events
from app.templating import STATIC_DIR
from app.web import cancel as cancel_web
from app.web import host as host_web
from app.web import reserve as reserve_web


def configure_logging() -> None:
    """Send the app's own logs (including FakeSender SMS) to stdout, next to uvicorn's."""
    app_log = logging.getLogger("app")
    if not app_log.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter("%(levelname)s:     %(name)s: %(message)s"))
        app_log.addHandler(handler)
    app_log.setLevel(logging.INFO)


def log_startup_config() -> None:
    """One line on boot saying how SMS will behave. Never logs secrets."""
    settings = get_settings()
    log = logging.getLogger("app.startup")
    sender = "TwilioSender" if settings.twilio_enabled else "FakeSender (SMS logged, not sent)"
    off = ", ".join(sorted(skipped_events(settings))) or "none"
    log.info(
        "SMS sender: %s; cancel links use %s; texts turned off: %s",
        sender,
        settings.public_base_url,
        off,
    )
    if settings.twilio_enabled and settings.public_base_url_is_local:
        log.warning(
            "PUBLIC_BASE_URL is %s but real SMS is on: cancel links won't open on "
            "customers' phones. Set it to the public domain.",
            settings.public_base_url,
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    log_startup_config()
    yield


def create_app() -> FastAPI:
    configure_logging()
    app = FastAPI(title="El Rocoto Waitlist", version="0.1.0", lifespan=lifespan)
    app.include_router(waitlist_api.router)
    app.include_router(cancel_web.router)
    app.include_router(host_web.router)
    app.include_router(reservations_api.router)
    app.include_router(reserve_web.router)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
