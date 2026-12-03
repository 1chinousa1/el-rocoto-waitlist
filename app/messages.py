"""SMS message wording. Kept in one place so it's easy to review and change."""

from app.models import Location


def cancel_link(public_base_url: str, token: str) -> str:
    return f"{public_base_url.rstrip('/')}/c/{token}"


def reservation_cancel_link(public_base_url: str, token: str) -> str:
    return f"{public_base_url.rstrip('/')}/r/{token}"


def reservation_code_message(code: str, party: int, date: str, time: str) -> str:
    return (
        f"Your El Rocoto reservation code is {code}. "
        f"Enter it to confirm your table for {party} on {date} at {time}."
    )


def reservation_confirmed_message(
    location: Location, party: int, date: str, time: str, link: str
) -> str:
    return (
        f"You're confirmed at El Rocoto ({location.display_name}) for {party} on {date} "
        f"at {time}. Need to cancel? Tap: {link}"
    )


def join_message(name: str, location: Location, quoted_wait_minutes: int, link: str) -> str:
    return (
        f"Hi {name}! You're on the waitlist at El Rocoto ({location.display_name}). "
        f"Estimated wait ~{quoted_wait_minutes} min. Need to cancel? Tap: {link}"
    )


def ready_message(name: str) -> str:
    return (
        f"Hi {name}, please come to the front of the host stand — "
        "your table should be ready shortly."
    )


def no_show_message(name: str) -> str:
    return (
        f"Hi {name}, we released your table since we couldn't reach you. "
        "If you're still here, please check with the host stand."
    )
