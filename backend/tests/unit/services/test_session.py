from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

import pytest

from app.models import AppSetting, AuthSession
from app.services.session import SessionService, SessionServiceError

pytestmark = pytest.mark.unit


def test_update_credentials_rejects_username_rename(isolated_db):
    del isolated_db
    service = SessionService()
    token = service.login(username="admin", password="admin123")["token"]

    with pytest.raises(SessionServiceError) as excinfo:
        service.update_credentials(
            token=token,
            current_password="admin123",
            username="renamed",
            password="newpass123",
        )
    assert excinfo.value.status_code == 400
    assert "fixed" in str(excinfo.value)

    # Nothing changed: existing session survives and credentials still work.
    assert service.check(token=token)["user"] == "admin"
    with pytest.raises(SessionServiceError):
        service.login(username="renamed", password="newpass123")
    assert service.login(username="admin", password="admin123")["username"] == "admin"


def test_update_credentials_still_validates_password_before_rename_check(isolated_db):
    del isolated_db
    service = SessionService()
    token = service.login(username="admin", password="admin123")["token"]

    # Wrong current password is reported as a credential failure, not a rename error.
    with pytest.raises(SessionServiceError) as excinfo:
        service.update_credentials(
            token=token,
            current_password="wrongpass",
            username="renamed",
            password="newpass123",
        )
    assert excinfo.value.status_code == 403

    # Unauthenticated rename attempt cannot inspect the stored username.
    with pytest.raises(SessionServiceError) as excinfo:
        service.update_credentials(
            token="bogus-token",
            current_password="admin123",
            username="renamed",
            password="newpass123",
        )
    assert excinfo.value.status_code == 401


def test_update_credentials_allows_password_change_with_same_username(isolated_db):
    del isolated_db
    service = SessionService()
    token = service.login(username="admin", password="admin123")["token"]

    result = service.update_credentials(
        token=token,
        current_password="admin123",
        username="admin",
        password="newpass123",
    )
    assert result["reauth_required"] is True

    # All sessions were wiped by the credential update.
    with pytest.raises(SessionServiceError) as excinfo:
        service.check(token=token)
    assert excinfo.value.status_code == 401

    # The new password works with the unchanged username.
    assert service.login(username="admin", password="newpass123")["username"] == "admin"


def test_password_scrypt_hashing_legacy_rehash_and_no_plaintext_fallback(isolated_db):
    session_factory = isolated_db["session_factory"]
    service = SessionService()

    # Fresh login bootstraps with scrypt$ prefix and urlsafe token (>= 40 chars).
    login = service.login(username="admin", password="admin123")
    assert len(login["token"]) >= 40
    with session_factory() as session:
        stored_hash = str(session.get(AppSetting, "auth.password_hash").value_json)
    assert stored_hash.startswith("scrypt$")

    # Legacy salt$sha256 is verified and transparently upgraded to scrypt$ on login.
    legacy_salt = "0123456789abcdef0123456789abcdef"
    legacy_digest = hashlib.sha256((legacy_salt + "legacyPass").encode("utf-8")).hexdigest()
    with session_factory() as session:
        session.get(AppSetting, "auth.password_hash").value_json = f"{legacy_salt}${legacy_digest}"
        session.commit()

    upgraded_login = service.login(username="admin", password="legacyPass")
    assert upgraded_login["username"] == "admin"
    with session_factory() as session:
        upgraded_hash = str(session.get(AppSetting, "auth.password_hash").value_json)
    assert upgraded_hash.startswith("scrypt$")

    # Plaintext stored value without '$' is rejected (no plaintext fallback).
    with session_factory() as session:
        session.get(AppSetting, "auth.password_hash").value_json = "plaintext-secret"
        session.commit()

    with pytest.raises(SessionServiceError) as excinfo:
        service.login(username="admin", password="plaintext-secret")
    assert excinfo.value.status_code == 401


def test_session_touch_throttling_expiry_pruning_and_rate_limiting(isolated_db, monkeypatch):
    session_factory = isolated_db["session_factory"]
    service = SessionService()

    token = service.login(username="admin", password="admin123", client_ip="10.0.0.1")["token"]
    with session_factory() as session:
        initial_last_seen = session.get(AuthSession, token).last_seen_at

    # Immediate check does not rewrite last_seen_at (throttled to >= 60s).
    assert service.check(token=token)["user"] == "admin"
    with session_factory() as session:
        assert session.get(AuthSession, token).last_seen_at == initial_last_seen

    # Backdate last_seen_at by 120s -> next check updates last_seen_at.
    stale_touch = datetime.now(timezone.utc) - timedelta(seconds=120)
    with session_factory() as session:
        row = session.get(AuthSession, token)
        row.last_seen_at = stale_touch
        session.commit()

    assert service.check(token=token)["user"] == "admin"
    with session_factory() as session:
        refreshed = session.get(AuthSession, token).last_seen_at
    assert refreshed.replace(tzinfo=timezone.utc) > stale_touch

    # Insert an expired session -> login prunes expired sessions.
    expired_at = datetime.now(timezone.utc) - timedelta(seconds=7200)
    with session_factory() as session:
        session.add(
            AuthSession(
                token="expired-token",
                username="admin",
                issued_at=expired_at,
                last_seen_at=expired_at,
            )
        )
        session.commit()

    service.login(username="admin", password="admin123", client_ip="10.0.0.1")
    with session_factory() as session:
        assert session.get(AuthSession, "expired-token") is None

    # Rate limiting returns 429 after max failed attempts.
    monkeypatch.setenv("TRISHUL_LOGIN_RATE_LIMIT_MAX_ATTEMPTS", "2")
    monkeypatch.setenv("TRISHUL_LOGIN_RATE_LIMIT_WINDOW_SECONDS", "60")
    for _ in range(2):
        with pytest.raises(SessionServiceError) as excinfo:
            service.login(username="admin", password="wrong", client_ip="203.0.113.5")
        assert excinfo.value.status_code == 401

    with pytest.raises(SessionServiceError) as excinfo:
        service.login(username="admin", password="admin123", client_ip="203.0.113.5")
    assert excinfo.value.status_code == 429


def test_session_touch_interval_scales_with_short_60s_timeout(isolated_db):
    session_factory = isolated_db["session_factory"]
    service = SessionService()
    service.app_settings.update_settings({"session_timeout_seconds": 60})

    token = service.login(username="admin", password="admin123", client_ip="10.0.0.2")["token"]

    # Within the scaled 15s touch interval (60 / 4 = 15s), last_seen_at is not rewritten.
    recent_touch = datetime.now(timezone.utc) - timedelta(seconds=5)
    with session_factory() as session:
        row = session.get(AuthSession, token)
        row.last_seen_at = recent_touch
        session.commit()

    assert service.check(token=token)["user"] == "admin"
    with session_factory() as session:
        assert session.get(AuthSession, token).last_seen_at.replace(tzinfo=timezone.utc) == recent_touch

    # Past 15s (e.g., 20s elapsed), check refreshes last_seen_at so a 60s session stays alive.
    active_touch = datetime.now(timezone.utc) - timedelta(seconds=20)
    with session_factory() as session:
        row = session.get(AuthSession, token)
        row.last_seen_at = active_touch
        session.commit()

    assert service.check(token=token)["user"] == "admin"
    with session_factory() as session:
        refreshed = session.get(AuthSession, token).last_seen_at.replace(tzinfo=timezone.utc)
    assert refreshed > active_touch

    # Past 60s without activity, the session expires.
    expired_touch = datetime.now(timezone.utc) - timedelta(seconds=65)
    with session_factory() as session:
        row = session.get(AuthSession, token)
        row.last_seen_at = expired_touch
        session.commit()

    with pytest.raises(SessionServiceError) as excinfo:
        service.check(token=token)
    assert excinfo.value.status_code == 401


def test_get_status_reports_dynamic_database_dialect(isolated_db, monkeypatch):
    del isolated_db
    from types import SimpleNamespace

    service = SessionService()
    token = service.login(username="admin", password="admin123")["token"]

    # Real SQLite session reports sqlite:* store metadata.
    sqlite_status = service.get_status(token=token)
    assert sqlite_status["credential_store"] == "sqlite:app_settings"
    assert sqlite_status["session_store"] == "sqlite:auth_sessions"

    # Simulated PostgreSQL dialect reports postgresql:* store metadata.
    real_factory = service.session_factory

    class _PostgresDialectSessionProxy:
        def __init__(self, inner):
            self._inner = inner
            self.bind = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))

        def __enter__(self):
            self._inner.__enter__()
            return self

        def __exit__(self, exc_type, exc, tb):
            return self._inner.__exit__(exc_type, exc, tb)

        def __getattr__(self, name):
            return getattr(self._inner, name)

    monkeypatch.setattr(
        service,
        "session_factory",
        lambda: _PostgresDialectSessionProxy(real_factory()),
    )

    pg_status = service.get_status(token=token)
    assert pg_status["credential_store"] == "postgresql:app_settings"
    assert pg_status["session_store"] == "postgresql:auth_sessions"
