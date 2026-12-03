"""Host-stand dashboard page, its staff PIN sign-in, and its service worker.

All list data loads client-side from the staff API (see app/auth.py for the PIN).
"""

from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Query, Request, status
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

from app import auth
from app.api.reservations import client_ip
from app.config import Settings, get_settings
from app.models import Location
from app.ratelimit import SlidingWindowLimiter
from app.templating import STATIC_DIR, templates

router = APIRouter(tags=["host"], include_in_schema=False)

REFRESH_SECONDS = 10

SettingsDep = Annotated[Settings, Depends(get_settings)]
LoginLimiterDep = Annotated[SlidingWindowLimiter, Depends(auth.get_login_limiter)]


def _safe_next(next_url: str | None) -> str:
    # Only ever send people back into the host page (no open redirects).
    if next_url and next_url.startswith("/host") and not next_url.startswith("/host/login"):
        return next_url
    return "/host"


def _not_configured(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request, "staff_login.html", {"state": "not_configured"}, status_code=503
    )


@router.get("/host", response_class=HTMLResponse)
def host_dashboard(
    request: Request,
    settings: SettingsDep,
    location: Annotated[Location | None, Query()] = None,
):
    access = auth.check(request, settings)
    if access == auth.StaffAccess.NOT_CONFIGURED:
        return _not_configured(request)
    if access == auth.StaffAccess.LOGIN:
        here = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse(f"/host/login?next={quote(here)}", status.HTTP_303_SEE_OTHER)
    return templates.TemplateResponse(
        request,
        "host.html",
        {
            "locations": list(Location),
            # None lets the tablet fall back to the location it last used.
            "initial_location": location.value if location else None,
            "refresh_seconds": REFRESH_SECONDS,
            "pin_enabled": bool(settings.staff_pin),
        },
    )


@router.get("/host/login", response_class=HTMLResponse)
def login_page(request: Request, settings: SettingsDep, next: str | None = None):
    if auth.check(request, settings) == auth.StaffAccess.NOT_CONFIGURED:
        return _not_configured(request)
    return templates.TemplateResponse(
        request, "staff_login.html", {"state": "enter", "next": _safe_next(next)}
    )


@router.post("/host/login", response_class=HTMLResponse)
def login(
    request: Request,
    settings: SettingsDep,
    limiter: LoginLimiterDep,
    pin: Annotated[str, Form()] = "",
    next: Annotated[str | None, Form()] = None,
):
    if not settings.staff_pin:
        if settings.public_base_url_is_local:
            return RedirectResponse(_safe_next(next), status.HTTP_303_SEE_OTHER)
        return _not_configured(request)

    ip = client_ip(request)
    if not limiter.would_allow(ip):
        return templates.TemplateResponse(
            request,
            "staff_login.html",
            {
                "state": "enter",
                "next": _safe_next(next),
                "error": "Too many wrong PINs. Wait 15 minutes and try again.",
            },
            status_code=429,
        )
    if not auth.pin_matches(settings, pin):
        limiter.record(ip)
        return templates.TemplateResponse(
            request,
            "staff_login.html",
            {"state": "enter", "next": _safe_next(next), "error": "Wrong PIN. Try again."},
            status_code=401,
        )

    resp = RedirectResponse(_safe_next(next), status.HTTP_303_SEE_OTHER)
    resp.set_cookie(
        auth.COOKIE_NAME,
        auth.make_session(settings),
        max_age=auth.SESSION_SECONDS,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        path="/",
    )
    return resp


@router.post("/host/logout")
def logout():
    resp = RedirectResponse("/host/login", status.HTTP_303_SEE_OTHER)
    resp.delete_cookie(auth.COOKIE_NAME, path="/")
    return resp


@router.get("/host-sw.js")
def host_service_worker():
    # Served from the site root (not /static/) so it may control /host.
    # no-cache: the browser checks for a new version on every visit.
    return FileResponse(
        STATIC_DIR / "host-sw.js",
        media_type="text/javascript",
        headers={"Cache-Control": "no-cache"},
    )
