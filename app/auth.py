"""Staff PIN for the host stand.

Staff enter STAFF_PIN once on /host/login. The tablet then holds a signed cookie for
SESSION_DAYS, so nobody types the PIN every shift. Guest pages (/reserve, /c/, /r/)
and the public booking API never need it.

The cookie is "<issued-at>.<hmac>", signed with a key derived from SECRET_KEY and the
PIN, so changing STAFF_PIN signs every tablet out. No server-side session table.

With no STAFF_PIN set, staff pages are open only while PUBLIC_BASE_URL is local
(development). On a public address they refuse to work until a PIN is set, so a
forgotten setting can't leave the host stand open to the internet.
"""

import hashlib
import hmac
import time
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

from app.config import Settings, get_settings
from app.ratelimit import SlidingWindowLimiter

COOKIE_NAME = "elrocoto_staff"
SESSION_DAYS = 30
SESSION_SECONDS = SESSION_DAYS * 24 * 3600
# Wrong-PIN protection: this many tries per IP in this window, then wait.
LOGIN_ATTEMPTS = (10, 15 * 60)


def _key(settings: Settings) -> bytes:
    secret = settings.secret_key or ""
    return hashlib.sha256(f"{secret}\0staff-pin\0{settings.staff_pin}".encode()).digest()


def make_session(settings: Settings, now: float | None = None) -> str:
    issued = str(int(time.time() if now is None else now))
    sig = hmac.new(_key(settings), issued.encode(), hashlib.sha256).hexdigest()
    return f"{issued}.{sig}"


def session_valid(settings: Settings, cookie: str | None, now: float | None = None) -> bool:
    if not cookie or "." not in cookie:
        return False
    issued, sig = cookie.split(".", 1)
    if not issued.isdigit():
        return False
    expected = hmac.new(_key(settings), issued.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return False
    age = (time.time() if now is None else now) - int(issued)
    return 0 <= age < SESSION_SECONDS


def pin_matches(settings: Settings, pin: str) -> bool:
    return bool(settings.staff_pin) and hmac.compare_digest(
        pin.strip().encode(), settings.staff_pin.encode()
    )


class StaffAccess:
    """Outcome of checking a request: allowed, needs the PIN, or not set up."""

    OK = "ok"
    LOGIN = "login"
    NOT_CONFIGURED = "not_configured"


def check(request: Request, settings: Settings) -> str:
    if not settings.staff_pin:
        return StaffAccess.OK if settings.public_base_url_is_local else StaffAccess.NOT_CONFIGURED
    if session_valid(settings, request.cookies.get(COOKIE_NAME)):
        return StaffAccess.OK
    return StaffAccess.LOGIN


def require_staff(request: Request, settings: Annotated[Settings, Depends(get_settings)]) -> None:
    """Dependency for the staff JSON API. The host page's JS sends the user to the PIN
    page on a 401."""
    access = check(request, settings)
    if access == StaffAccess.NOT_CONFIGURED:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Staff PIN not set up (set STAFF_PIN)."
        )
    if access == StaffAccess.LOGIN:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Enter the staff PIN.")


@lru_cache
def get_login_limiter() -> SlidingWindowLimiter:
    return SlidingWindowLimiter(*LOGIN_ATTEMPTS)
