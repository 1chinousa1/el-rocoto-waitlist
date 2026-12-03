"""Restaurant-level constants for online reservations.

Change these here; everything else (validation, the /reserve form's time picker,
SMS formatting) reads from this module.
"""

from datetime import time
from zoneinfo import ZoneInfo

# Both locations are in LA County.
TIMEZONE = ZoneInfo("America/Los_Angeles")

# First and last bookable seating time per weekday (Monday=0 ... Sunday=6), local time.
# A day missing from this dict is closed for online reservations.
# PLACEHOLDER hours: confirm with the restaurant.
_DEFAULT_HOURS = (time(11, 0), time(20, 30))
RESERVATION_HOURS: dict[int, tuple[time, time]] = dict.fromkeys(range(7), _DEFAULT_HOURS)

SLOT_MINUTES = 15  # bookable times fall on the quarter hour
MIN_LEAD_MINUTES = 30  # earliest booking is this far from now
MAX_DAYS_AHEAD = 60  # how far ahead guests can book

MAX_ONLINE_PARTY_SIZE = 12  # larger parties are asked to call

CONFIRM_CODE_TTL_MINUTES = 15  # unconfirmed holds expire after this
MAX_CODE_ATTEMPTS = 5  # wrong codes before the hold is released

# In-process sliding windows for POST /api/reservations: (max requests, window seconds)
RATE_LIMIT_PER_PHONE = (3, 60 * 60)
RATE_LIMIT_PER_IP = (10, 60 * 60)
