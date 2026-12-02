"""FastAPI application entrypoint."""

import logging
import sys

from fastapi import FastAPI

from app.api import waitlist as waitlist_api
from app.web import cancel as cancel_web


def configure_logging() -> None:
    """Send the app's own logs (including FakeSender SMS) to stdout, next to uvicorn's."""
    app_log = logging.getLogger("app")
    if not app_log.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter("%(levelname)s:     %(name)s: %(message)s"))
        app_log.addHandler(handler)
    app_log.setLevel(logging.INFO)


def create_app() -> FastAPI:
    configure_logging()
    app = FastAPI(title="El Rocoto Waitlist", version="0.1.0")
    app.include_router(waitlist_api.router)
    app.include_router(cancel_web.router)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
