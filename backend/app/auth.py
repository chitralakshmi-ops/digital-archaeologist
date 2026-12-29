"""Minimal authentication helpers: password hashing, sessions, CSRF, throttling.

No secrets or passwords are hardcoded. Passwords are hashed with Werkzeug's
scrypt (salted and slow); sessions use Flask's signed HttpOnly cookie.
"""

from __future__ import annotations

import re
import secrets
import time
from functools import wraps

from flask import g, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash

USERNAME_RE = re.compile(r"^[a-z0-9._-]{3,32}$")
PASSWORD_MIN_LENGTH = 12
CSRF_HEADER = "X-CSRF-Token"
LOGIN_MAX_ATTEMPTS = 10
LOGIN_WINDOW_SECONDS = 300

# Simple per-process throttle; with multiple Gunicorn workers, add nginx rate
# limiting for stronger protection.
_login_attempts: dict[tuple[str, str], list[float]] = {}
_dummy_hash: str | None = None


def normalize_username(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip().lower()


def validate_credentials(username: object, password: object) -> tuple[str, str | None]:
    """Return (normalized_username, validation_error_or_None)."""
    clean_username = normalize_username(username)
    if not USERNAME_RE.fullmatch(clean_username):
        return "", "Username must be 3-32 characters using letters, numbers, '.', '_' or '-'."
    if not isinstance(password, str) or len(password) < PASSWORD_MIN_LENGTH:
        return clean_username, f"Password must be at least {PASSWORD_MIN_LENGTH} characters."
    return clean_username, None


def hash_password(password: str) -> str:
    return generate_password_hash(password)


def verify_password(password_hash: object, password: str) -> bool:
    if not isinstance(password_hash, str) or not password_hash:
        return False
    return check_password_hash(password_hash, password)


def verify_password_for_unknown_user(password: str) -> None:
    """Spend comparable CPU time on unknown usernames to reduce enumeration."""
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = hash_password("not-a-real-account-password")
    check_password_hash(_dummy_hash, password)


def start_session(user: dict[str, object]) -> None:
    """Rotate/sign a fresh session for an authenticated user."""
    session.clear()
    session["user_id"] = int(user["id"])
    session["username"] = str(user["username"])
    session["is_admin"] = bool(user.get("is_admin"))
    session["csrf_token"] = secrets.token_urlsafe(32)
    session.permanent = True


def clear_session() -> None:
    session.clear()


def csrf_token() -> str:
    token = session.get("csrf_token")
    return token if isinstance(token, str) else ""


def load_current_user() -> None:
    """Attach the DB-backed current user to `g` on every request."""
    g.current_user = None
    user_id = session.get("user_id")
    if not isinstance(user_id, int) or isinstance(user_id, bool) or user_id < 1:
        return
    from app.services.user_store import get_user_by_id

    try:
        g.current_user = get_user_by_id(user_id)
    except Exception:
        g.current_user = None


def current_user() -> dict[str, object] | None:
    return getattr(g, "current_user", None)


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_user() is None:
            return (
                jsonify(
                    {
                        "error": {
                            "code": "authentication_required",
                            "message": "Sign in to view your saved investigations.",
                        }
                    }
                ),
                401,
            )
        return view(*args, **kwargs)

    return wrapped


def csrf_protected(view):
    """Require the session CSRF token for authenticated state-changing requests."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_user() is not None and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            expected = csrf_token()
            provided = request.headers.get(CSRF_HEADER, "")
            if not expected or not secrets.compare_digest(expected, provided):
                return (
                    jsonify(
                        {
                            "error": {
                                "code": "csrf_failed",
                                "message": "Invalid security token. Refresh the page and try again.",
                            }
                        }
                    ),
                    403,
                )
        return view(*args, **kwargs)

    return wrapped


def throttle_login(identity: str) -> bool:
    """Return True when the login attempt is allowed, False when rate-limited."""
    key = (request.remote_addr or "unknown", identity)
    now = time.monotonic()
    recent = [ts for ts in _login_attempts.get(key, []) if now - ts < LOGIN_WINDOW_SECONDS]
    if len(recent) >= LOGIN_MAX_ATTEMPTS:
        _login_attempts[key] = recent
        return False
    recent.append(now)
    _login_attempts[key] = recent
    return True


def clear_login_throttle(identity: str) -> None:
    _login_attempts.pop((request.remote_addr or "unknown", identity), None)


def reset_login_throttle() -> None:
    """Helper for tests."""
    _login_attempts.clear()
