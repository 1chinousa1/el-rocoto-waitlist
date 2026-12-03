"""Restaurant-level constants for online reservations.

Change these here; everything else (validation, the /reserve form's time picker,
SMS formatting) reads from this module.
"""

from datetime import time
from zoneinfo import ZoneInfo

from app.models import Location

# Both locations are in LA County.
TIMEZONE = ZoneInfo("America/Los_Angeles")

# Opening hours per location and weekday (Monday=0 ... Sunday=6), local time:
# (opens, closes). A weekday missing from a location is closed for online reservations.
_MON_THU = (time(11, 0), time(20, 30))
_FRI = (time(11, 0), time(21, 30))
_SUN = (time(9, 30), time(20, 30))
_WEEK = {0: _MON_THU, 1: _MON_THU, 2: _MON_THU, 3: _MON_THU, 4: _FRI, 6: _SUN}

OPENING_HOURS: dict[Location, dict[int, tuple[time, time]]] = {
    Location.cerritos: _WEEK | {5: (time(11, 0), time(21, 30))},
    Location.gardena: _WEEK | {5: (time(9, 30), time(21, 30))},
}

# The latest online booking is this long before closing. (Staff bookings aren't limited.)
LAST_BOOKING_BEFORE_CLOSE_MIN = 60


def booking_window(location: Location, weekday: int) -> tuple[time, time] | None:
    """First and last bookable seating time, or None if closed that weekday."""
    hours = OPENING_HOURS[location].get(weekday)
    if hours is None:
        return None
    opens, closes = hours
    last = closes.hour * 60 + closes.minute - LAST_BOOKING_BEFORE_CLOSE_MIN
    return opens, time(last // 60, last % 60)


SLOT_MINUTES = 15  # bookable times fall on the quarter hour
MIN_LEAD_MINUTES = 30  # earliest booking is this far from now
MAX_DAYS_AHEAD = 60  # how far ahead guests can book

MAX_ONLINE_PARTY_SIZE = 12  # larger parties are asked to call

CONFIRM_CODE_TTL_MINUTES = 15  # unconfirmed holds expire after this
MAX_CODE_ATTEMPTS = 5  # wrong codes before the hold is released

# In-process sliding windows for POST /api/reservations: (max requests, window seconds)
RATE_LIMIT_PER_PHONE = (3, 60 * 60)
RATE_LIMIT_PER_IP = (10, 60 * 60)
