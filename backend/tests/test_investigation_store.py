"""Unit tests for immutable snapshot store (mocked DB; no real MySQL)."""

from __future__ import annotations

import json

import pytest

from app.services import investigation_store as store
from app.services.repo_url import RepoRef


class FakeCursor:
    def __init__(self, *, row=None, rows=None, lastrowid=1):
        self.row = row
        self.rows = rows or []
        self.lastrowid = lastrowid
        self.executed = []
        self.closed = False

    def execute(self, sql, params=None):
        self.executed.append((" ".join(sql.split()), params))

    def fetchone(self):
        return self.row

    def fetchall(self):
        return list(self.rows)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.closed = True
        return False


class FakeConnection:
    def __init__(self, cursor):
        self._cursor = cursor
        self.committed = False
        self.rolled_back = False
        self.closed = False

    def cursor(self):
        return self._cursor

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        self.closed = True


def _repo_ref():
    return RepoRef(owner="OctoCat", repo="Hello-World", url="https://github.com/OctoCat/Hello-World")


def _report():
    return {
        "repository": {
            "owner": "OctoCat",
            "repo": "Hello-World",
            "url": "https://github.com/OctoCat/Hello-World",
            "default_branch": "main",
            "archived": False,
            "disabled": False,
            "pushed_at": "2024-01-01T00:00:00Z",
        },
        "collected_at": "2024-01-02T00:00:00+00:00",
        "partial": False,
        "sources": [],
        "unavailable_sections": [],
        "assessment": {"facts": [], "indicators": [], "limitations": []},
    }


def test_save_snapshot_inserts_immutable_payload_and_returns_metadata():
    row = {"id": 42, "created_at": type("DT", (), {"isoformat": lambda self: "2024-01-02T03:04:05+00:00"})()}
    cur = FakeCursor(row=row, lastrowid=42)
    conn = FakeConnection(cur)
    report = _report()

    result = store.save_snapshot(_repo_ref(), report, owner_user_id=7, connection=conn)

    assert result == {"snapshot_id": 42, "saved_at": "2024-01-02T03:04:05+00:00"}
    assert conn.committed is True
    assert conn.rolled_back is False
    assert conn.closed is False

    insert_sql, params = cur.executed[0]
    assert insert_sql.startswith("INSERT INTO investigation_snapshots")
    assert "snapshot_json" in insert_sql
    assert "owner_user_id" in insert_sql
    assert params[0] == 7  # owner strictly from session
    # Normalized case-insensitive identity keys.
    assert params[1] == "octocat"
    assert params[2] == "hello-world"
    assert params[3] == "https://github.com/OctoCat/Hello-World"
    assert params[4] == "OctoCat"
    assert params[5] == "Hello-World"
    assert params[11] == 0  # partial
    assert params[12] == store.SCHEMA_VERSION
    stored_payload = json.loads(params[13])
    assert stored_payload == report
    # No DB-generated response metadata is stored inside the snapshot payload.
    assert "snapshot_id" not in stored_payload
    assert "saved" not in stored_payload
    assert "saved_at" not in stored_payload

    select_sql, select_params = cur.executed[1]
    assert "SELECT id, created_at" in select_sql
    assert select_params == (42,)


def test_save_snapshot_rolls_back_on_error():
    class BoomCursor(FakeCursor):
        def execute(self, sql, params=None):
            super().execute(sql, params)
            raise RuntimeError("db down")

    conn = FakeConnection(BoomCursor())
    with pytest.raises(RuntimeError):
        store.save_snapshot(_repo_ref(), _report(), owner_user_id=7, connection=conn)

    assert conn.committed is False
    assert conn.rolled_back is True


def test_save_snapshot_rolls_back_and_closes_owned_connection_on_commit_failure(monkeypatch):
    class CommitBoomConnection(FakeConnection):
        def commit(self):
            self.committed = True
            raise RuntimeError("commit failed")

    conn = CommitBoomConnection(FakeCursor(row={"id": 1, "created_at": "2024-01-01T00:00:00+00:00"}, lastrowid=1))
    monkeypatch.setattr(store, "get_connection", lambda: conn)

    with pytest.raises(RuntimeError):
        store.save_snapshot(_repo_ref(), _report(), owner_user_id=7, connection=None)

    assert conn.rolled_back is True
    assert conn.closed is True


def test_list_snapshots_normalizes_repo_filter_and_bounds_limit():
    rows = [
        {
            "id": 5,
            "created_at": "2024-01-02T00:00:00+00:00",
            "repo_owner": "octocat",
            "repo_name": "hello-world",
            "repo_url": "https://github.com/OctoCat/Hello-World",
            "target_owner": "OctoCat",
            "target_repo": "Hello-World",
            "default_branch": "main",
            "repository_archived": 0,
            "repository_disabled": 0,
            "repository_pushed_at": "2024-01-01T00:00:00Z",
            "source_collected_at": "2024-01-02T00:00:00+00:00",
            "partial": 0,
            "schema_version": 1,
        }
    ]
    cur = FakeCursor(rows=rows)
    conn = FakeConnection(cur)

    items = store.list_snapshots(owner_user_id=7, owner="OctoCat", repo="Hello-World", limit=999, connection=conn)

    assert len(items) == 1
    assert items[0]["snapshot_id"] == 5
    assert items[0]["partial"] is False
    sql, params = cur.executed[0]
    assert "WHERE owner_user_id = %s AND repo_owner = %s AND repo_name = %s" in sql
    assert params == (7, "octocat", "hello-world", store.MAX_LIST_LIMIT)
    assert conn.closed is False


def test_list_snapshots_defaults_invalid_limit_and_omits_where_without_filter():
    cur = FakeCursor(rows=[])
    conn = FakeConnection(cur)

    items = store.list_snapshots(owner_user_id=7, limit="bad", connection=conn)

    assert items == []
    sql, params = cur.executed[0]
    assert "WHERE owner_user_id = %s" in sql
    assert params == (7, store.DEFAULT_LIST_LIMIT)


def test_get_snapshot_returns_none_for_invalid_id():
    assert store.get_snapshot("abc", owner_user_id=7) is None
    assert store.get_snapshot(0, owner_user_id=7) is None


@pytest.mark.parametrize("owner_id", [None, 0, -1, "abc", True])
def test_store_requires_valid_owner_for_every_operation(owner_id):
    conn = FakeConnection(FakeCursor())
    with pytest.raises(ValueError):
        store.save_snapshot(_repo_ref(), _report(), owner_user_id=owner_id, connection=conn)
    with pytest.raises(ValueError):
        store.list_snapshots(owner_user_id=owner_id, connection=conn)
    with pytest.raises(ValueError):
        store.get_snapshot(1, owner_user_id=owner_id, connection=conn)
    assert conn._cursor.executed == []


def test_get_snapshot_returns_metadata_and_exact_report():
    report = _report()
    row = {
        "id": 7,
        "created_at": "2024-01-02T00:00:00+00:00",
        "repo_owner": "octocat",
        "repo_name": "hello-world",
        "repo_url": "https://github.com/OctoCat/Hello-World",
        "target_owner": "OctoCat",
        "target_repo": "Hello-World",
        "default_branch": "main",
        "repository_archived": 0,
        "repository_disabled": 0,
        "repository_pushed_at": "2024-01-01T00:00:00Z",
        "source_collected_at": "2024-01-02T00:00:00+00:00",
        "partial": 0,
        "schema_version": 1,
        "snapshot_json": json.dumps(report),
    }
    conn = FakeConnection(FakeCursor(row=row))

    snapshot = store.get_snapshot(7, owner_user_id=7, connection=conn)
    get_sql, get_params = conn._cursor.executed[0]
    assert "WHERE id = %s AND owner_user_id = %s" in get_sql
    assert get_params == (7, 7)

    assert snapshot["snapshot_id"] == 7
    assert snapshot["repo_owner"] == "octocat"
    assert snapshot["report"] == report
    # Stored report is returned as-is (no DB metadata injected).
    assert "snapshot_id" not in snapshot["report"]


def test_list_snapshots_closes_owned_connection_on_success_and_query_failure(monkeypatch):
    rows = [{
        "id": 1, "created_at": "2024-01-01T00:00:00+00:00", "repo_owner": "octocat", "repo_name": "hello-world",
        "repo_url": "https://github.com/OctoCat/Hello-World", "target_owner": "OctoCat", "target_repo": "Hello-World",
        "default_branch": "main", "repository_archived": 0, "repository_disabled": 0,
        "repository_pushed_at": None, "source_collected_at": None, "partial": 0, "schema_version": 1,
    }]
    conn = FakeConnection(FakeCursor(rows=rows))
    monkeypatch.setattr(store, "get_connection", lambda: conn)

    items = store.list_snapshots(owner_user_id=7, connection=None)

    assert items[0]["snapshot_id"] == 1
    assert conn.closed is True

    class BoomCursor(FakeCursor):
        def execute(self, sql, params=None):
            raise RuntimeError("query failed")

    boom_conn = FakeConnection(BoomCursor())
    monkeypatch.setattr(store, "get_connection", lambda: boom_conn)
    with pytest.raises(RuntimeError):
        store.list_snapshots(owner_user_id=7, connection=None)
    assert boom_conn.closed is True
    assert boom_conn.committed is False


def test_get_snapshot_closes_owned_connection_on_success_and_query_failure(monkeypatch):
    row = {
        "id": 3, "created_at": "2024-01-01T00:00:00+00:00", "repo_owner": "octocat", "repo_name": "hello-world",
        "repo_url": "https://github.com/OctoCat/Hello-World", "target_owner": "OctoCat", "target_repo": "Hello-World",
        "default_branch": "main", "repository_archived": 0, "repository_disabled": 0,
        "repository_pushed_at": None, "source_collected_at": None, "partial": 0, "schema_version": 1,
        "snapshot_json": json.dumps(_report()),
    }
    conn = FakeConnection(FakeCursor(row=row))
    monkeypatch.setattr(store, "get_connection", lambda: conn)

    snapshot = store.get_snapshot(3, owner_user_id=7, connection=None)

    assert snapshot["snapshot_id"] == 3
    assert conn.closed is True

    class BoomCursor(FakeCursor):
        def execute(self, sql, params=None):
            raise RuntimeError("query failed")

    boom_conn = FakeConnection(BoomCursor())
    monkeypatch.setattr(store, "get_connection", lambda: boom_conn)
    with pytest.raises(RuntimeError):
        store.get_snapshot(3, owner_user_id=7, connection=None)
    assert boom_conn.closed is True
    assert boom_conn.committed is False