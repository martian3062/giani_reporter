"""Email + password sign-in for the dashboard, limited to an allow-list.

* Accounts come from ``DASHBOARD_ACCOUNTS``: ``email=hash;email=hash;...``
  (at most ``MAX_ACCOUNTS``). Hashes are PBKDF2-SHA256 with a per-user salt,
  written by ``scripts/dashboard_users.py``; plain passwords are never stored.
* A successful login sets an HttpOnly, Secure, SameSite=Lax session cookie,
  signed with HMAC-SHA256 using ``SESSION_SECRET``. No server-side session store.
* Failed logins are rate limited per client IP and per email.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field

COOKIE_NAME = "giani_session"
SESSION_SECONDS = 7 * 24 * 3600
MAX_ACCOUNTS = 3
PBKDF2_ITERATIONS = 310_000
MAX_FAILURES = 5
FAILURE_WINDOW_SECONDS = 15 * 60


def hash_password(password: str, *, iterations: int = PBKDF2_ITERATIONS) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return f"pbkdf2_sha256${iterations}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, iterations, salt, digest = encoded.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        expected = base64.b64decode(digest)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt), int(iterations))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def parse_accounts(raw: str) -> dict[str, str]:
    accounts: dict[str, str] = {}
    for item in (raw or "").split(";"):
        if "=" not in item:
            continue
        email, encoded = item.split("=", 1)
        email = email.strip().lower()
        if email and encoded.strip():
            accounts[email] = encoded.strip()
    if len(accounts) > MAX_ACCOUNTS:
        raise ValueError(f"DASHBOARD_ACCOUNTS allows at most {MAX_ACCOUNTS} emails, got {len(accounts)}")
    return accounts


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


@dataclass
class Authenticator:
    accounts: dict[str, str]
    secret: str
    secure_cookie: bool = True
    _failures: dict[str, deque] = field(default_factory=lambda: defaultdict(deque))

    @property
    def enabled(self) -> bool:
        return bool(self.accounts and self.secret)

    # --- sessions -------------------------------------------------------------

    def issue(self, email: str, *, now: float | None = None) -> str:
        payload = _b64(json.dumps({"e": email, "x": int((now or time.time()) + SESSION_SECONDS)}).encode())
        signature = _b64(hmac.new(self.secret.encode(), payload.encode(), hashlib.sha256).digest())
        return f"{payload}.{signature}"

    def read(self, token: str | None, *, now: float | None = None) -> str | None:
        """Return the email for a valid, unexpired session from an allowed account."""
        if not token or "." not in token or not self.secret:
            return None
        payload, signature = token.rsplit(".", 1)
        expected = _b64(hmac.new(self.secret.encode(), payload.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(signature, expected):
            return None
        try:
            data = json.loads(_unb64(payload))
        except ValueError:
            return None
        email = str(data.get("e", "")).lower()
        if int(data.get("x", 0)) < (now or time.time()) or email not in self.accounts:
            return None  # expired, or the email was removed from the allow-list
        return email

    # --- login with rate limiting ---------------------------------------------

    def _blocked(self, key: str, now: float) -> bool:
        attempts = self._failures[key]
        while attempts and now - attempts[0] > FAILURE_WINDOW_SECONDS:
            attempts.popleft()
        return len(attempts) >= MAX_FAILURES

    def login(self, email: str, password: str, client: str, *, now: float | None = None) -> tuple[str | None, str]:
        """Return (session token, "") or (None, reason)."""
        now = now or time.time()
        email = (email or "").strip().lower()
        keys = (f"ip:{client}", f"email:{email}")
        if any(self._blocked(k, now) for k in keys):
            return None, "Too many failed attempts. Wait 15 minutes and try again."
        encoded = self.accounts.get(email)
        # Hash even for unknown emails so response time does not reveal the allow-list.
        ok = verify_password(password, encoded or hash_password("decoy", iterations=1000)) and encoded is not None
        if not ok:
            for k in keys:
                self._failures[k].append(now)
            return None, "Email or password is incorrect, or this email is not authorised."
        for k in keys:
            self._failures.pop(k, None)
        return self.issue(email, now=now), ""
