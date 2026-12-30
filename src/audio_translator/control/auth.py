"""Operator login (PROJ-5, AK-7 to AK-14).

One password (``OPERATOR_PASSWORD``) and a signed cookie (``SESSION_SECRET``), no database.
The cookie holds only its issue time, a random value and a signature; it stays valid for
12 hours, also after a restart, and becomes invalid when the password changes. Five wrong
passwords in a row lock the login for 30 seconds. Nothing secret is logged or returned.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass

COOKIE_NAME = "at_operator"
LOGIN_TTL_S = 12 * 3600
MAX_FAILURES = 5
LOCK_S = 30.0
CSRF_HEADER = "X-Operator-Request"
"""Every Operator request must carry this header: other websites cannot set it (AK-13)."""


def is_local_client(host: str | None) -> bool:
    """True for a connection from this machine (loopback address)."""
    if not host:
        return False
    try:
        address = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return False
    if address.is_loopback:
        return True
    mapped = getattr(address, "ipv4_mapped", None)
    return mapped is not None and mapped.is_loopback


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


@dataclass
class LoginResult:
    ok: bool
    cookie: str | None = None
    retry_after_s: float = 0.0
    """> 0 while the login is locked (AK-11)."""


class Auth:
    def __init__(
        self,
        password: str,
        secret: str,
        *,
        now: Callable[[], float] = time.time,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        # the key depends on the password too: a new password ends all old logins
        self._key = hashlib.sha256(
            b"at-operator-v1\0" + secret.encode() + b"\0" + password.encode()
        ).digest()
        self._password = hashlib.sha256(password.encode()).digest()
        self._now = now
        self._monotonic = monotonic
        self._failures = 0
        self._locked_until = 0.0

    def _sign(self, payload: str) -> str:
        return _b64(hmac.new(self._key, payload.encode(), hashlib.sha256).digest())

    def issue(self) -> str:
        payload = f"v1.{int(self._now())}.{secrets.token_urlsafe(12)}"
        return f"{payload}.{self._sign(payload)}"

    def valid(self, cookie: str | None) -> bool:
        if not cookie or cookie.count(".") != 3:
            return False
        payload, signature = cookie.rsplit(".", 1)
        if not hmac.compare_digest(self._sign(payload), signature):
            return False
        try:
            issued = int(payload.split(".")[1])
        except ValueError:
            return False
        age = self._now() - issued
        return -60 <= age < LOGIN_TTL_S

    def locked_for(self) -> float:
        return max(0.0, self._locked_until - self._monotonic())

    def login(self, password: str) -> LoginResult:
        wait = self.locked_for()
        if wait > 0:
            return LoginResult(False, retry_after_s=wait)
        given = hashlib.sha256(password.encode()).digest()
        if hmac.compare_digest(given, self._password):
            self._failures = 0
            return LoginResult(True, cookie=self.issue())
        self._failures += 1
        if self._failures >= MAX_FAILURES:
            self._failures = 0
            self._locked_until = self._monotonic() + LOCK_S
            return LoginResult(False, retry_after_s=LOCK_S)
        return LoginResult(False)
