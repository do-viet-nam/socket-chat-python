"""Database exceptions, account validation and timestamps."""

from datetime import datetime, timezone
import re

ITERATIONS = 600_000


class DataError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def validate_credentials(username, password):
    if (
        not isinstance(username, str)
        or not re.fullmatch(r"[A-Za-z0-9_]{3,20}", username)
        or username.lower() == "server"
    ):
        raise DataError(
            "INVALID_NAME", "Ten 3-20 chu cai ASCII, so, _; khong dung server"
        )
    if not isinstance(password, str) or not 8 <= len(password) <= 128:
        raise DataError("INVALID_PASSWORD", "Mat khau can 8-128 ky tu")
    try:
        password.encode("utf-8")
    except UnicodeEncodeError:
        raise DataError(
            "INVALID_PASSWORD", "Mat khau khong phai Unicode hop le"
        ) from None


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")
