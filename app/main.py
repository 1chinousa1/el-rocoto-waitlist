"""FastAPI application entrypoint."""

from fastapi import FastAPI

from app.api import waitlist as waitlist_api
from app.web import cancel as cancel_web


def create_app() -> FastAPI:
    app = FastAPI(title="El Rocoto Waitlist", version="0.1.0")
    app.include_router(waitlist_api.router)
    app.include_router(cancel_web.router)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
