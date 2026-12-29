"""Authentication endpoints: register, login, logout, current session."""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from app import auth
from app.services.user_store import (
    UsernameTaken,
    create_user,
    get_user_by_username,
)

bp = Blueprint("auth", __name__)


def _public_user(user: dict) -> dict:
    return {
        "id": int(user["id"]),
        "username": str(user["username"]),
        "is_admin": bool(user.get("is_admin")),
    }


def _auth_payload(user: dict) -> dict:
    return {
        "user": _public_user(user),
        "csrf_token": auth.csrf_token(),
    }


@bp.post("/auth/register")
@auth.csrf_protected
def register():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return (
            jsonify({"error": {"code": "invalid_json", "message": "Request body must be a JSON object with 'username' and 'password'."}}),
            400,
        )

    username, error = auth.validate_credentials(payload.get("username"), payload.get("password"))
    if error:
        return jsonify({"error": {"code": "invalid_credentials_input", "message": error}}), 400

    try:
        user = create_user(username, auth.hash_password(payload["password"]))
    except UsernameTaken:
        return jsonify({"error": {"code": "username_taken", "message": "That username is already registered."}}), 409
    except Exception:
        return jsonify({"error": {"code": "auth_unavailable", "message": "Registration is temporarily unavailable."}}), 503

    auth.start_session(user)
    return jsonify(_auth_payload(user)), 201


@bp.post("/auth/login")
@auth.csrf_protected
def login():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return (
            jsonify({"error": {"code": "invalid_json", "message": "Request body must be a JSON object with 'username' and 'password'."}}),
            400,
        )

    username = auth.normalize_username(payload.get("username"))
    password = payload.get("password")
    if not username or not isinstance(password, str) or not password:
        return (
            jsonify({"error": {"code": "invalid_credentials", "message": "Invalid username or password."}}),
            401,
        )

    if not auth.throttle_login(username):
        return (
            jsonify({"error": {"code": "too_many_attempts", "message": "Too many sign-in attempts. Try again later."}}),
            429,
        )

    try:
        user = get_user_by_username(username)
    except Exception:
        return jsonify({"error": {"code": "auth_unavailable", "message": "Sign-in is temporarily unavailable."}}), 503

    if user is None or not auth.verify_password(user.get("password_hash"), password):
        if user is None:
            auth.verify_password_for_unknown_user(password)
        return (
            jsonify({"error": {"code": "invalid_credentials", "message": "Invalid username or password."}}),
            401,
        )

    auth.clear_login_throttle(username)
    auth.start_session(user)
    return jsonify(_auth_payload(user)), 200


@bp.post("/auth/logout")
@auth.csrf_protected
def logout():
    auth.clear_session()
    return jsonify({"ok": True}), 200


@bp.get("/auth/me")
def me():
    user = auth.current_user()
    if user is None:
        return jsonify({"authenticated": False, "user": None, "csrf_token": ""}), 200
    return jsonify({"authenticated": True, "user": _public_user(user), "csrf_token": auth.csrf_token()}), 200
