"""Auth endpoint and session security tests (mocked DB; no real MySQL)."""

from __future__ import annotations

import pytest

from app import auth as auth_module
from app import create_app
from app.api import auth as auth_api
from app.services import user_store


class FakeCursor:
    def __init__(self, *, row=None, rows=None, lastrowid=1, error=None):
        self.row = row
        self.rows = rows or []
        self.lastrowid = lastrowid
        self.executed = []
        self.error = error
        self.rowcount = 0

    def execute(self, sql, params=None):
        self.executed.append((" ".join(sql.split()), params))
        if self.error is not None:
            raise self.error
        if "UPDATE investigation_snapshots" in sql:
            self.rowcount = 3

    def fetchone(self):
        return self.row

    def fetchall(self):
        return list(self.rows)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class FakeConnection:
    def __init__(self, cursor):
        self.cursor_obj = cursor
        self.committed = False
        self.rolled_back = False
        self.closed = False

    def cursor(self):
        return self.cursor_obj

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def _stub_user_by_id(monkeypatch):
    """Never connect to real MySQL when loading session state in auth tests."""
    monkeypatch.setattr(user_store, "get_user_by_id", lambda uid: None)


def _client():
    app = create_app()
    app.config.update(TESTING=True)
    return app.test_client()


def _register_payload(username="alice", password="correct-horse-battery"):
    return {"username": username, "password": password}


def test_register_hashes_password_and_starts_secure_session(monkeypatch):
    created = {}

    def fake_create_user(username, password_hash, *, is_admin=False):
        created.update({"username": username, "password_hash": password_hash, "is_admin": is_admin})
        return {"id": 11, "username": username, "is_admin": is_admin}

    monkeypatch.setattr(auth_api, "create_user", fake_create_user)
    monkeypatch.setattr(user_store, "get_user_by_id", lambda uid: {"id": uid, "username": "alice", "is_admin": False})

    res = _client().post("/api/auth/register", json=_register_payload())
    assert res.status_code == 201
    body = res.get_json()
    assert body["user"] == {"id": 11, "username": "alice", "is_admin": False}
    assert body["csrf_token"]
    assert "password" not in res.get_data(as_text=True)
    assert created["username"] == "alice"
    assert created["is_admin"] is False
    assert created["password_hash"] != "correct-horse-battery"
    assert auth_module.verify_password(created["password_hash"], "correct-horse-battery")
    assert "HttpOnly" in res.headers["Set-Cookie"]
    assert "SameSite=Lax" in res.headers["Set-Cookie"]


@pytest.mark.parametrize(
    "payload",
    [
        {"username": "ab", "password": "correct-horse-battery"},
        {"username": "bad name!", "password": "correct-horse-battery"},
        {"username": "alice", "password": "short"},
        {"username": "alice"},
    ],
)
def test_register_rejects_invalid_input(monkeypatch, payload):
    monkeypatch.setattr(auth_api, "create_user", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("should not insert")))
    res = _client().post("/api/auth/register", json=payload)
    assert res.status_code == 400
    assert res.get_json()["error"]["code"] == "invalid_credentials_input"


def test_register_rejects_duplicate_username(monkeypatch):
    def duplicate(*_a, **_k):
        raise user_store.UsernameTaken()

    monkeypatch.setattr(auth_api, "create_user", duplicate)
    res = _client().post("/api/auth/register", json=_register_payload())
    assert res.status_code == 409
    assert res.get_json()["error"]["code"] == "username_taken"


def test_login_success_and_me_and_logout(monkeypatch):
    password_hash = auth_module.hash_password("correct-horse-battery")
    user = {"id": 3, "username": "alice", "password_hash": password_hash, "is_admin": False}
    monkeypatch.setattr(auth_api, "get_user_by_username", lambda name: user if name == "alice" else None)
    monkeypatch.setattr(user_store, "get_user_by_id", lambda uid: user if uid == 3 else None)
    auth_module.reset_login_throttle()

    client = _client()
    assert client.get("/api/auth/me").get_json() == {"authenticated": False, "user": None, "csrf_token": ""}

    res = client.post("/api/auth/login", json=_register_payload())
    assert res.status_code == 200
    token = res.get_json()["csrf_token"]
    assert token and res.get_json()["user"]["username"] == "alice"
    assert "password_hash" not in res.get_json()["user"]

    me = client.get("/api/auth/me").get_json()
    assert me["authenticated"] is True
    assert me["csrf_token"] == token

    assert client.post("/api/auth/logout", headers={auth_module.CSRF_HEADER: token}).status_code == 200
    assert client.get("/api/auth/me").get_json()["authenticated"] is False


def test_login_generic_failure_and_rate_limit(monkeypatch):
    user = {"id": 3, "username": "alice", "password_hash": "scrypt:fake", "is_admin": False}
    monkeypatch.setattr(auth_api, "get_user_by_username", lambda name: user if name == "alice" else None)
    monkeypatch.setattr(auth_module, "verify_password", lambda _hash, password: password == "correct-horse-battery")
    monkeypatch.setattr(auth_module, "verify_password_for_unknown_user", lambda _password: None)
    auth_module.reset_login_throttle()

    client = _client()
    for username in ("alice", "nobody"):
        res = client.post("/api/auth/login", json={"username": username, "password": "wrong-password-here"})
        assert res.status_code == 401
        assert res.get_json()["error"] == {"code": "invalid_credentials", "message": "Invalid username or password."}

    limited = client.post("/api/auth/login", json=_register_payload())
    assert limited.status_code == 200  # successful login clears the throttle
    auth_module.reset_login_throttle()

    for _ in range(auth_module.LOGIN_MAX_ATTEMPTS):
        client.post("/api/auth/login", json={"username": "alice", "password": "wrong-password-here"})
    blocked = client.post("/api/auth/login", json={"username": "alice", "password": "wrong-password-here"})
    assert blocked.status_code == 429
    assert blocked.get_json()["error"]["code"] == "too_many_attempts"


def test_csrf_token_required_for_logout_and_authenticated_login(monkeypatch):
    password_hash = auth_module.hash_password("correct-horse-battery")
    user = {"id": 3, "username": "alice", "password_hash": password_hash, "is_admin": False}
    monkeypatch.setattr(auth_api, "get_user_by_username", lambda name: user if name == "alice" else None)
    monkeypatch.setattr(user_store, "get_user_by_id", lambda uid: user if uid == 3 else None)
    auth_module.reset_login_throttle()

    client = _client()
    login = client.post("/api/auth/login", json=_register_payload())
    token = login.get_json()["csrf_token"]

    assert client.post("/api/auth/logout").status_code == 403
    assert client.post("/api/auth/logout", headers={auth_module.CSRF_HEADER: "wrong"}).status_code == 403
    assert client.post("/api/auth/logout", headers={auth_module.CSRF_HEADER: token}).status_code == 200


def test_production_requires_secret_key():
    from app.config import Config as CurrentConfig

    class ProductionLikeConfig(CurrentConfig):
        SECRET_KEY = ""
        DEBUG = False

    with pytest.raises(ValueError, match="SECRET_KEY"):
        create_app(ProductionLikeConfig)


def test_admin_bootstrap_creates_admin_and_assigns_existing_reports_only():
    pw_hash = auth_module.hash_password("admin-strong-password")
    cur = FakeCursor(row=None, lastrowid=1)
    conn = FakeConnection(cur)

    admin = user_store.update_admin_credentials("chitra_admin", pw_hash, connection=conn)
    assigned = user_store.assign_orphan_snapshots(admin["id"], connection=conn)

    assert admin["is_admin"] is True
    assert assigned == 3
    insert_sql, params = cur.executed[1]
    assert insert_sql.startswith("INSERT INTO users")
    assert params[2] == 1
    backfill_sql, backfill_params = cur.executed[2]
    assert backfill_sql == "UPDATE investigation_snapshots SET owner_user_id = %s WHERE owner_user_id IS NULL"
    assert backfill_params == (1,)
    assert conn.committed is True
    assert all("snapshot_json" not in sql for sql, _ in cur.executed)
