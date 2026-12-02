import pytest

from app.phone import InvalidPhoneError, normalize_phone


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("5625551234", "+15625551234"),
        ("(562) 555-1234", "+15625551234"),
        ("562.555.1234", "+15625551234"),
        ("1-562-555-1234", "+15625551234"),
        ("+1 562 555 1234", "+15625551234"),
        ("+51 1 234 5678", "+5112345678"),
        ("  562 555 1234  ", "+15625551234"),
    ],
)
def test_normalize_valid(raw, expected):
    assert normalize_phone(raw) == expected


@pytest.mark.parametrize("raw", ["", "12345", "25625551234", "+123", "abc", "562555123456"])
def test_normalize_invalid(raw):
    with pytest.raises(InvalidPhoneError):
        normalize_phone(raw)


def test_normalize_none():
    with pytest.raises(InvalidPhoneError):
        normalize_phone(None)  # type: ignore[arg-type]
