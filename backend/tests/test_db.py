"""Unit tests for Milestone 6A DB helpers (mocked; no real MySQL)."""

from pathlib import Path

import pytest

from app import db as db_module
from app.config import Config


class FakeCursor:
    def __init__(self):
        self.executed = []
        self.closed = False

    def execute(self, sql):
        self.executed.append(sql)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.closed = True
        return False


class FakeConnection:
    def __init__(self):
        self.cursor_obj = FakeCursor()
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


class FakeDictCursor:
    pass


def test_db_config_uses_explicit_env_vars(monkeypatch):
    monkeypatch.setenv("DB_HOST", "db.example.local")
    monkeypatch.setenv("DB_PORT", "3307")
    monkeypatch.setenv("DB_USER", "da_user")
    monkeypatch.setenv("DB_PASSWORD", "secret_value")
    monkeypatch.setenv("DB_NAME", "da_db")
    monkeypatch.setattr(Config, "DB_HOST", "db.example.local")
    monkeypatch.setattr(Config, "DB_PORT", "3307")
    monkeypatch.setattr(Config, "DB_USER", "da_user")
    monkeypatch.setattr(Config, "DB_PASSWORD", "secret_value")
    monkeypatch.setattr(Config, "DB_NAME", "da_db")
    monkeypatch.setattr(db_module, "_require_pymysql", lambda: (object(), FakeDictCursor))

    cfg = db_module.get_db_config()
    assert cfg["host"] == "db.example.local"
    assert cfg["port"] == 3307
    assert cfg["user"] == "da_user"
    assert cfg["password"] == "secret_value"
    assert cfg["database"] == "da_db"
    assert cfg["charset"] == "utf8mb4"
    assert cfg["autocommit"] is False
    assert cfg["cursorclass"] is FakeDictCursor


def test_db_config_rejects_invalid_port_when_requested(monkeypatch):
    monkeypatch.setenv("DB_PORT", "not-a-number")
    monkeypatch.setattr(Config, "DB_PORT", "not-a-number")
    monkeypatch.setattr(db_module, "_require_pymysql", lambda: (object(), FakeDictCursor))

    with pytest.raises(ValueError) as exc:
        db_module.get_db_config()

    assert str(exc.value) == "DB_PORT must be an integer."


def test_db_config_rejects_out_of_range_port(monkeypatch):
    monkeypatch.setenv("DB_PORT", "70000")
    monkeypatch.setattr(Config, "DB_PORT", "70000")
    monkeypatch.setattr(db_module, "_require_pymysql", lambda: (object(), FakeDictCursor))

    with pytest.raises(ValueError) as exc:
        db_module.get_db_config()

    assert str(exc.value) == "DB_PORT must be between 1 and 65535."


def test_db_config_sets_connection_timeouts_by_default(monkeypatch):
    monkeypatch.setattr(Config, "DB_SSL_CA", "")
    monkeypatch.setattr(Config, "DB_CONNECT_TIMEOUT", "10")
    monkeypatch.setattr(Config, "DB_READ_TIMEOUT", "30")
    monkeypatch.setattr(Config, "DB_WRITE_TIMEOUT", "30")
    monkeypatch.setattr(db_module, "_require_pymysql", lambda: (object(), FakeDictCursor))

    cfg = db_module.get_db_config()
    assert cfg["connect_timeout"] == 10
    assert cfg["read_timeout"] == 30
    assert cfg["write_timeout"] == 30
    assert "ssl" not in cfg


def test_db_config_uses_verified_tls_when_ca_configured(monkeypatch):
    monkeypatch.setattr(Config, "DB_SSL_CA", "/etc/ssl/rds/global-bundle.pem")
    monkeypatch.setattr(Config, "DB_REQUIRE_SSL", True)
    monkeypatch.setattr(Config, "DB_CONNECT_TIMEOUT", "7")
    monkeypatch.setattr(Config, "DB_READ_TIMEOUT", "15")
    monkeypatch.setattr(Config, "DB_WRITE_TIMEOUT", "20")
    monkeypatch.setattr(db_module, "_require_pymysql", lambda: (object(), FakeDictCursor))

    cfg = db_module.get_db_config()
    assert cfg["ssl"] == {"ca": "/etc/ssl/rds/global-bundle.pem", "check_hostname": True}
    assert cfg["connect_timeout"] == 7
    assert cfg["read_timeout"] == 15
    assert cfg["write_timeout"] == 20


def test_db_config_requires_ca_when_ssl_required(monkeypatch):
    monkeypatch.setattr(Config, "DB_SSL_CA", "")
    monkeypatch.setattr(Config, "DB_REQUIRE_SSL", True)
    monkeypatch.setattr(db_module, "_require_pymysql", lambda: (object(), FakeDictCursor))

    with pytest.raises(ValueError) as exc:
        db_module.get_db_config()
    assert "DB_SSL_CA" in str(exc.value)


def test_db_config_rejects_invalid_timeout_when_requested(monkeypatch):
    monkeypatch.setattr(Config, "DB_CONNECT_TIMEOUT", "0")
    monkeypatch.setattr(db_module, "_require_pymysql", lambda: (object(), FakeDictCursor))

    with pytest.raises(ValueError) as exc:
        db_module.get_db_config()
    assert str(exc.value) == "DB_CONNECT_TIMEOUT must be a positive integer."


def test_invalid_db_port_does_not_break_app_import(monkeypatch):
    """Import/startup path must not parse DB_PORT unless DB is requested."""
    monkeypatch.setenv("DB_PORT", "bad")
    import importlib
    import app.config as config_module

    reloaded = importlib.reload(config_module)
    assert reloaded.Config.DB_PORT == "bad"


def test_get_connection_passes_config_to_pymysql(monkeypatch):
    captured = {}
    sentinel = object()

    class FakePyMySQL:
        @staticmethod
        def connect(**kwargs):
            captured.update(kwargs)
            return sentinel

    monkeypatch.setattr(db_module, "_require_pymysql", lambda: (FakePyMySQL, FakeDictCursor))
    conn = db_module.get_connection(config={"host": "127.0.0.1", "user": "u"})

    assert conn is sentinel
    assert captured == {"host": "127.0.0.1", "user": "u"}


def test_split_sql_statements_ignores_comments_and_keeps_quoted_semicolons():
    sql = """
    -- leading comment
    CREATE TABLE t1 (note VARCHAR(20) DEFAULT 'a; b');
    /* block comment; with semicolon */
    INSERT INTO t1 (note) VALUES ('it''s ; ok');
    """
    assert db_module._split_sql_statements(sql) == [
        "CREATE TABLE t1 (note VARCHAR(20) DEFAULT 'a; b')",
        "INSERT INTO t1 (note) VALUES ('it''s ; ok')",
    ]


def test_init_db_executes_migration_and_commits(tmp_path):
    migration = tmp_path / "001.sql"
    migration.write_text(
        "CREATE TABLE IF NOT EXISTS t1 (id INT);\nCREATE TABLE IF NOT EXISTS t2 (id INT);\n",
        encoding="utf-8",
    )
    conn = FakeConnection()

    executed = db_module.init_db(connection=conn, migration_path=migration)

    assert executed == [
        "CREATE TABLE IF NOT EXISTS t1 (id INT)",
        "CREATE TABLE IF NOT EXISTS t2 (id INT)",
    ]
    assert conn.cursor_obj.executed == executed
    assert conn.committed is True
    assert conn.rolled_back is False
    assert conn.closed is False  # caller-owned connection


def test_init_db_executes_real_initial_migration(tmp_path):
    conn = FakeConnection()

    executed = db_module.init_db(connection=conn)

    assert len(executed) == 1
    stmt = executed[0].lower()
    assert stmt.startswith("create table if not exists investigation_snapshots")
    assert "snapshot_json json not null" in stmt
    assert "index idx_repo_created" in stmt
    assert conn.cursor_obj.executed == executed
    assert conn.committed is True
    assert conn.closed is False


def test_init_db_owns_connection_and_closes(monkeypatch, tmp_path):
    migration = tmp_path / "001.sql"
    migration.write_text("CREATE TABLE IF NOT EXISTS t1 (id INT);", encoding="utf-8")
    conn = FakeConnection()
    monkeypatch.setattr(db_module, "get_connection", lambda: conn)

    db_module.init_db(connection=None, migration_path=migration)

    assert conn.committed is True
    assert conn.closed is True


def test_init_db_rolls_back_on_error(tmp_path):
    migration = tmp_path / "001.sql"
    migration.write_text("CREATE TABLE IF NOT EXISTS t1 (id INT);", encoding="utf-8")

    class BoomCursor(FakeCursor):
        def execute(self, sql):
            super().execute(sql)
            raise RuntimeError("boom")

    class BoomConnection(FakeConnection):
        def __init__(self):
            super().__init__()
            self.cursor_obj = BoomCursor()

        def cursor(self):
            return self.cursor_obj

    conn = BoomConnection()

    try:
        db_module.init_db(connection=conn, migration_path=migration)
        assert False, "expected error"
    except RuntimeError as err:
        assert str(err) == "boom"

    assert conn.committed is False
    assert conn.rolled_back is True


def test_initial_migration_contains_immutable_snapshot_table():
    sql = (Path(db_module.__file__).resolve().parents[1] / "db" / "migrations" / "001_create_investigation_snapshots.sql").read_text(encoding="utf-8")
    lowered = sql.lower()
    assert "create table if not exists investigation_snapshots" in lowered
    assert "snapshot_json json not null" in lowered
    assert "repo_owner varchar(100) not null" in lowered
    assert "repo_name varchar(100) not null" in lowered
    assert "index idx_repo_created" in lowered
    assert "index idx_created" in lowered
    # Immutability guard: no destructive statements in migration.
    assert "drop table" not in lowered
    assert "update investigation_snapshots" not in lowered
    assert "delete from investigation_snapshots" not in lowered


def test_init_db_migrations_executes_both_migrations_additively():
    conn = FakeConnection()

    executed = db_module.init_db_migrations(connection=conn)

    assert len(executed) == 4  # 001 (1 statement) + 002 (3 statements)
    assert conn.cursor_obj.executed == executed
    assert conn.committed is True
    assert conn.rolled_back is False
    lowered = "\n".join(executed).lower()
    assert "create table if not exists users" in lowered
    assert "add column owner_user_id bigint unsigned null" in lowered
    assert "add index idx_owner_created" in lowered
    assert "snapshot_json" in lowered
    assert "drop table" not in lowered
    assert "delete from" not in lowered


def test_ownership_migration_never_rewrites_existing_reports():
    sql = db_module.OWNERSHIP_MIGRATION.read_text(encoding="utf-8").lower()
    assert "create table if not exists users" in sql
    assert "owner_user_id" in sql
    assert "update investigation_snapshots" not in sql
    assert "delete from investigation_snapshots" not in sql