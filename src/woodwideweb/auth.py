from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import time

COOKIE = "www_session"
LIFETIME_S = 30 * 86400
MAX_FAILURES = 5


def load_secret(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT value FROM meta WHERE key='session_secret'").fetchone()
    if row:
        return row[0]
    secret = secrets.token_hex(32)
    conn.execute("INSERT INTO meta(key, value) VALUES('session_secret', ?)", (secret,))
    return secret


class Sessions:
    """Single shared password, stateless signed session cookies, global brute-force brake."""

    def __init__(self, password: str, secret: str):
        self.password = password
        self._secret = secret.encode()
        self._failures = 0
        self._locked_until = 0.0

    @property
    def required(self) -> bool:
        return bool(self.password)

    def _sign(self, payload: str) -> str:
        return hmac.new(self._secret, payload.encode(), hashlib.sha256).hexdigest()

    def issue(self) -> str:
        payload = f"{int(time.time()) + LIFETIME_S}.{secrets.token_hex(8)}"
        return f"{payload}.{self._sign(payload)}"

    def valid(self, token: str | None) -> bool:
        if not self.required:
            return True
        if not token or token.count(".") != 2:
            return False
        payload, _, signature = token.rpartition(".")
        if not hmac.compare_digest(signature, self._sign(payload)):
            return False
        expiry = payload.split(".")[0]
        return expiry.isdigit() and int(expiry) > time.time()

    def locked_for(self) -> float:
        return max(0.0, self._locked_until - time.monotonic())

    def check(self, password: str) -> bool:
        if self.locked_for() > 0:
            return False
        if hmac.compare_digest(password.encode(), self.password.encode()):
            self._failures = 0
            return True
        self._failures += 1
        if self._failures >= MAX_FAILURES:
            self._locked_until = time.monotonic() + min(600.0, 15.0 * 2 ** (self._failures - MAX_FAILURES))
        return False
