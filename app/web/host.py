"""Host-stand dashboard page. All data loads client-side from /api/waitlist."""

from typing import Annotated

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse

from app.models import Location
from app.templating import templates

router = APIRouter(tags=["host"], include_in_schema=False)

REFRESH_SECONDS = 10


@router.get("/host", response_class=HTMLResponse)
def host_dashboard(request: Request, location: Annotated[Location | None, Query()] = None):
    return templates.TemplateResponse(
        request,
        "host.html",
        {
            "locations": list(Location),
            # None lets the tablet fall back to the location it last used.
            "initial_location": location.value if location else None,
            "refresh_seconds": REFRESH_SECONDS,
        },
    )
