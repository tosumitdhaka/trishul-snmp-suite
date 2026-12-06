from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select

from app.core.config import Settings, get_settings
from app.db.session import create_session_factory
from app.models import AppSetting, AuthSession
from app.services.app_settings import AppSettingsService

_AUTH_USERNAME_KEY = "auth.username"
_AUTH_PASSWORD_HASH_KEY = "auth.password_hash"
_SQLITE_CREDENTIAL_STORE = "sqlite:app_settings"
_SQLITE_SESSION_STORE = "sqlite:auth_sessions"

_SCRYPT_PREFIX = "scrypt"
_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32
_LAST_SEEN_TOUCH_INTERVAL_SECONDS = 60


class _LoginRateLimiter:
    """In-memory sliding-window rate limiter keyed by (client_ip, username)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._failures: dict[tuple[str, str], deque[float]] = {}

    def _limits(self) -> tuple[int, float]:
        try:
            max_attempts = int(os.getenv("TRISHUL_LOGIN_RATE_LIMIT_MAX_ATTEMPTS", "10"))
        except ValueError:
            max_attempts = 10
        try:
            window_seconds = float(os.getenv("TRISHUL_LOGIN_RATE_LIMIT_WINDOW_SECONDS", "300"))
        except ValueError:
            window_seconds = 300.0
        return max_attempts, window_seconds

    def _prune(self, bucket: deque[float], now: float, window_seconds: float) -> None:
        cutoff = now - window_seconds
        while bucket and bucket[0] < cutoff:
            bucket.popleft()

    def check(self, *, client_ip: str | None, username: str) -> None:
        max_attempts, window_seconds = self._limits()
        if max_attempts <= 0 or window_seconds <= 0:
            return
        key = ((client_ip or "unknown").strip() or "unknown", username)
        now = time.monotonic()
        with self._lock:
            bucket = self._failures.get(key)
            if not bucket:
                return
            self._prune(bucket, now, window_seconds)
            if not bucket:
                self._failures.pop(key, None)
                return
            if len(bucket) >= max_attempts:
                raise SessionServiceError(
                    "Too many failed login attempts. Please try again later.",
                    status_code=429,
                )

    def record_failure(self, *, client_ip: str | None, username: str) -> None:
        max_attempts, window_seconds = self._limits()
        if max_attempts <= 0 or window_seconds <= 0:
            return
        key = ((client_ip or "unknown").strip() or "unknown", username)
        now = time.monotonic()
        with self._lock:
            bucket = self._failures.setdefault(key, deque())
            self._prune(bucket, now, window_seconds)
            bucket.append(now)

    def record_success(self, *, client_ip: str | None, username: str) -> None:
        key = ((client_ip or "unknown").strip() or "unknown", username)
        with self._lock:
            self._failures.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()


_LOGIN_RATE_LIMITER = _LoginRateLimiter()


def reset_login_rate_limiter() -> None:
    """Clear login rate-limit buckets (used by tests and reset flows)."""
    _LOGIN_RATE_LIMITER.reset()


class SessionServiceError(RuntimeError):
    """Raised when session operations fail."""

    def __init__(self, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


class SessionService:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.session_factory = create_session_factory(self.settings.database_url)
        self.app_settings = AppSettingsService(self.settings)

    def login(
        self,
        *,
        username: str,
        password: str,
        client_ip: str | None = None,
    ) -> dict[str, str]:
        normalized_username = username.strip()
        if not normalized_username or not password:
            raise SessionServiceError("username and password are required.")

        _LOGIN_RATE_LIMITER.check(client_ip=client_ip, username=normalized_username)

        with self.session_factory() as session:
            stored = self._load_credentials(session)
            if not secrets.compare_digest(normalized_username, stored["username"]):
                _LOGIN_RATE_LIMITER.record_failure(client_ip=client_ip, username=normalized_username)
                raise SessionServiceError("Invalid credentials.", status_code=401)
            if not self._verify_password(password, stored["password"]):
                _LOGIN_RATE_LIMITER.record_failure(client_ip=client_ip, username=normalized_username)
                raise SessionServiceError("Invalid credentials.", status_code=401)

            _LOGIN_RATE_LIMITER.record_success(client_ip=client_ip, username=normalized_username)

            if self._needs_rehash(stored["password"]):
                self._set_setting_value(
                    session,
                    _AUTH_PASSWORD_HASH_KEY,
                    self._hash_password(password),
                )

            issued_at = datetime.now(timezone.utc)
            timeout_seconds = self._effective_session_timeout()
            cutoff = issued_at - timedelta(seconds=timeout_seconds)
            session.execute(delete(AuthSession).where(AuthSession.last_seen_at < cutoff))

            token = secrets.token_urlsafe(32)
            session.add(
                AuthSession(
                    token=token,
                    username=normalized_username,
                    issued_at=issued_at,
                    last_seen_at=issued_at,
                )
            )
            session.commit()
            return {"token": token, "username": normalized_username}

    def logout(self, *, token: str | None) -> dict[str, str]:
        with self.session_factory() as session:
            _username, auth_session = self._require_session(session, token=token, touch=False)
            session.delete(auth_session)
            session.commit()
        return {"status": "logged_out"}

    def check(self, *, token: str | None) -> dict[str, str]:
        return {
            "status": "authenticated",
            "user": self.require_username(token),
        }

    def get_status(self, *, token: str | None) -> dict[str, object]:
        with self.session_factory() as session:
            username, auth_session = self._require_session(session, token=token, touch=True)
            timeout_seconds = self._effective_session_timeout()
            issued_at = self._normalize_dt(auth_session.issued_at)
            last_seen_at = self._normalize_dt(auth_session.last_seen_at)
            expires_at = last_seen_at + timedelta(seconds=timeout_seconds)
            remaining_seconds = max(
                0,
                int((expires_at - datetime.now(timezone.utc)).total_seconds()),
            )
            stored = self._load_credentials(session)
            active_session_count = int(
                session.scalar(select(func.count()).select_from(AuthSession)) or 0
            )
            return {
                "status": "authenticated",
                "user": username,
                "issued_at": issued_at.isoformat(),
                "expires_at": expires_at.isoformat(),
                "remaining_seconds": remaining_seconds,
                "active_session_count": active_session_count,
                "configured_username": stored["username"],
                "credential_store": _SQLITE_CREDENTIAL_STORE,
                "session_store": _SQLITE_SESSION_STORE,
            }

    def update_credentials(
        self,
        *,
        token: str | None,
        current_password: str,
        username: str,
        password: str,
    ) -> dict[str, object]:
        normalized_username = username.strip()
        if not normalized_username:
            raise SessionServiceError("username is required.")
        if not current_password:
            raise SessionServiceError("current_password is required.")
        if not password:
            raise SessionServiceError("password is required.")
        if len(password) < 6:
            raise SessionServiceError("password must be at least 6 characters.")

        with self.session_factory() as session:
            self._require_session(session, token=token, touch=False)
            stored = self._load_credentials(session)
            if not self._verify_password(current_password, stored["password"]):
                raise SessionServiceError("Current password incorrect.", status_code=403)

            if normalized_username != stored["username"]:
                raise SessionServiceError(
                    "The username is fixed and cannot be changed.",
                    status_code=400,
                )

            self._store_credentials(
                session,
                username=normalized_username,
                password_hash=self._hash_password(password),
            )
            session.execute(delete(AuthSession))
            session.commit()
            return {
                "status": "updated",
                "message": "Credentials updated. Please log in again.",
                "reauth_required": True,
            }

    def require_username(self, token: str | None) -> str:
        with self.session_factory() as session:
            username, _auth_session = self._require_session(session, token=token, touch=True)
            return username

    def validate_token(
        self,
        token: str | None,
        *,
        touch: bool = False,
    ) -> tuple[bool, str | None, str | None]:
        with self.session_factory() as session:
            try:
                username, _auth_session = self._require_session(session, token=token, touch=touch)
            except SessionServiceError as exc:
                return False, None, str(exc)
            return True, username, None

    def _require_session(
        self,
        session,
        *,
        token: str | None,
        touch: bool,
    ) -> tuple[str, AuthSession]:
        if not token:
            raise SessionServiceError(
                "Invalid or missing session token.",
                status_code=401,
            )

        auth_session = session.get(AuthSession, token)
        if auth_session is None:
            raise SessionServiceError(
                "Invalid or missing session token.",
                status_code=401,
            )

        now = datetime.now(timezone.utc)
        last_seen_at = self._normalize_dt(auth_session.last_seen_at)
        elapsed = (now - last_seen_at).total_seconds()
        effective_timeout = self._effective_session_timeout()
        if elapsed > effective_timeout:
            session.delete(auth_session)
            session.commit()
            raise SessionServiceError(
                "Session expired. Please log in again.",
                status_code=401,
            )

        touch_interval = min(_LAST_SEEN_TOUCH_INTERVAL_SECONDS, max(1.0, effective_timeout / 4.0))
        if touch and elapsed >= touch_interval:
            auth_session.last_seen_at = now
            session.commit()

        return auth_session.username, auth_session

    def _load_credentials(self, session) -> dict[str, str]:
        username_setting = session.get(AppSetting, _AUTH_USERNAME_KEY)
        password_setting = session.get(AppSetting, _AUTH_PASSWORD_HASH_KEY)
        username = self._setting_value(username_setting)
        password_hash = self._setting_value(password_setting)
        if username and password_hash:
            return {
                "username": username,
                "password": password_hash,
            }

        bootstrap = self._load_bootstrap_credentials_from_file() or self._default_credentials()
        normalized_username = str(bootstrap["username"]).strip() or self._default_credentials()["username"]
        raw_password = str(bootstrap["password"])
        normalized_password = (
            raw_password
            if self._is_hashed_password(raw_password)
            else self._hash_password(raw_password)
        )
        self._store_credentials(
            session,
            username=normalized_username,
            password_hash=normalized_password,
        )
        session.commit()
        return {
            "username": normalized_username,
            "password": normalized_password,
        }

    def _store_credentials(self, session, *, username: str, password_hash: str) -> None:
        self._set_setting_value(session, _AUTH_USERNAME_KEY, username)
        self._set_setting_value(session, _AUTH_PASSWORD_HASH_KEY, password_hash)

    def _setting_value(self, setting: AppSetting | None) -> str | None:
        if setting is None or setting.value_json is None:
            return None
        value = str(setting.value_json).strip()
        return value or None

    def _set_setting_value(self, session, key: str, value: str) -> None:
        setting = session.get(AppSetting, key)
        if setting is None:
            setting = AppSetting(key=key, value_json=value)
            session.add(setting)
        else:
            setting.value_json = value

    def _load_bootstrap_credentials_from_file(self) -> dict[str, str] | None:
        path = self.settings.secrets_file
        if not path.exists():
            return None

        try:
            stored = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            return None

        username = str(stored.get("username") or "").strip()
        password = str(stored.get("password") or "")
        if not username or not password:
            return None
        return {
            "username": username,
            "password": password,
        }

    def _is_hashed_password(self, value: str) -> bool:
        if value.startswith(f"{_SCRYPT_PREFIX}$"):
            return len(value.split("$")) == 6
        if "$" in value:
            salt, digest = value.split("$", 1)
            return len(salt) == 32 and len(digest) == 64
        return False

    def _needs_rehash(self, stored: str) -> bool:
        return not stored.startswith(f"{_SCRYPT_PREFIX}$")

    def _hash_password(self, password: str) -> str:
        salt = os.urandom(16)
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=_SCRYPT_N,
            r=_SCRYPT_R,
            p=_SCRYPT_P,
            dklen=_SCRYPT_DKLEN,
        )
        return (
            f"{_SCRYPT_PREFIX}${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}"
            f"${salt.hex()}${derived.hex()}"
        )

    def _verify_password(self, plain: str, stored: str) -> bool:
        if not stored or "$" not in stored:
            return False
        if stored.startswith(f"{_SCRYPT_PREFIX}$"):
            parts = stored.split("$")
            if len(parts) != 6:
                return False
            _, n_s, r_s, p_s, salt_hex, expected_hex = parts
            try:
                n = int(n_s)
                r = int(r_s)
                p = int(p_s)
                salt = bytes.fromhex(salt_hex)
                expected_bytes = bytes.fromhex(expected_hex)
            except ValueError:
                return False
            if n <= 1 or r <= 0 or p <= 0 or not salt or not expected_bytes:
                return False
            try:
                derived = hashlib.scrypt(
                    plain.encode("utf-8"),
                    salt=salt,
                    n=n,
                    r=r,
                    p=p,
                    dklen=len(expected_bytes),
                )
            except ValueError:
                return False
            return secrets.compare_digest(derived, expected_bytes)

        salt, expected_hash = stored.split("$", 1)
        if not salt or not expected_hash:
            return False
        digest = hashlib.sha256((salt + plain).encode("utf-8")).hexdigest()
        return secrets.compare_digest(digest, expected_hash)

    def _default_credentials(self) -> dict[str, str]:
        return {
            "username": os.getenv("ADMIN_USER", "admin"),
            "password": os.getenv("ADMIN_PASS", "admin123"),
        }

    def _effective_session_timeout(self) -> int:
        return self.app_settings.get_int("session_timeout_seconds")

    def _normalize_dt(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value


def reset_session_store(settings: Settings | None = None) -> None:
    reset_login_rate_limiter()
    runtime_settings = settings or get_settings()
    session_factory = create_session_factory(runtime_settings.database_url)
    with session_factory() as session:
        session.execute(delete(AuthSession))
        session.commit()
