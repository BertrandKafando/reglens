"""Login, sessions and throttling. Pure logic over a Store: no HTTP here.

- The session token is random (256 bits), sent once in an HttpOnly cookie; only its
  SHA-256 is stored.
- Wrong e-mail and wrong password give the same error and take the same time.
- After `max_failures` failed logins for one e-mail within `window`, that e-mail is
  locked for the rest of the window (in memory, per process).
- Deny by default: a disabled account, or one whose e-mail is not in the directory
  (config/groups.yaml, which gives the groups), cannot log in.
"""

from __future__ import annotations

import hashlib
import secrets
import threading
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta

from reglens.auth.passwords import DUMMY_HASH, verify_password
from reglens.auth.store import Account, Store
from reglens.retrieval.access import Directory


class LoginFailed(Exception):
    """Wrong e-mail or password, disabled account, or account outside the directory."""


class TooManyAttempts(Exception):
    """Too many failed logins for this e-mail: try again later."""


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class AuthService:
    def __init__(
        self,
        store: Store,
        directory: Directory,
        *,
        session_ttl: timedelta = timedelta(hours=12),
        max_failures: int = 5,
        window: timedelta = timedelta(minutes=15),
    ) -> None:
        self.store = store
        self.directory = directory
        self.session_ttl = session_ttl
        self.max_failures = max_failures
        self.window = window
        self._failures: dict[str, deque[datetime]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _recent_failures(self, email: str, now: datetime) -> deque[datetime]:
        failures = self._failures[email]
        while failures and failures[0] <= now - self.window:
            failures.popleft()
        return failures

    def login(self, email: str, password: str, now: datetime | None = None) -> tuple[str, Account]:
        """Returns (session token, account). The token is shown to nobody but the cookie."""
        now = now or datetime.now(UTC)
        email = email.strip().lower()
        with self._lock:
            if len(self._recent_failures(email, now)) >= self.max_failures:
                raise TooManyAttempts
        found = self.store.credentials(email)
        ok = verify_password(password, found[1] if found else DUMMY_HASH)
        account = found[0] if found else None
        if not (ok and account and not account.disabled and email in self.directory.users):
            with self._lock:
                self._recent_failures(email, now).append(now)
            raise LoginFailed
        with self._lock:
            self._failures.pop(email, None)
        token = secrets.token_urlsafe(32)
        self.store.create_session(account.id, token_hash(token), now + self.session_ttl)
        return token, account

    def account(self, token: str | None, now: datetime | None = None) -> Account | None:
        if not token:
            return None
        account = self.store.session_account(token_hash(token), now or datetime.now(UTC))
        # Disabled, or removed from the directory since login: the session is dead.
        if account is None or account.disabled or account.email not in self.directory.users:
            return None
        return account

    def logout(self, token: str | None) -> None:
        if token:
            self.store.delete_session(token_hash(token))
