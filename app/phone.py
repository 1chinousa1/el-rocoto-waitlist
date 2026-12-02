"""Phone normalization to E.164."""

import re

_NON_DIGITS = re.compile(r"\D")


class InvalidPhoneError(ValueError):
    pass


def normalize_phone(raw: str, default_country_code: str = "1") -> str:
    """Normalize a user-typed phone number to E.164.

    - 10 digits            -> +1XXXXXXXXXX (US default)
    - 11 digits starting 1 -> +1XXXXXXXXXX
    - leading '+'          -> kept as an international number (8-15 digits)
    """
    if raw is None:
        raise InvalidPhoneError("phone is required")
    raw = raw.strip()
    digits = _NON_DIGITS.sub("", raw)

    if raw.startswith("+"):
        if 8 <= len(digits) <= 15:
            return f"+{digits}"
        raise InvalidPhoneError(f"invalid international phone number: {raw!r}")

    if len(digits) == 10:
        return f"+{default_country_code}{digits}"
    if len(digits) == 11 and digits.startswith(default_country_code):
        return f"+{digits}"
    raise InvalidPhoneError(f"invalid phone number: {raw!r}")
