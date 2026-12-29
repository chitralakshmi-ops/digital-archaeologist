"""Small MySQL helpers for Milestone 6 (PyMySQL).

Design goals:
- explicit configuration via DB_* env vars (no hidden globals)
- immutable snapshot storage is handled by later store code; this module only
  provides connection/init helpers
- no SQL is executed on import
- callers must never log or expose DB_PASSWORD / connection objects

Supported migration SQL format (minimal, handwritten):
- UTF-8 .sql files containing one or more MySQL statements separated by `;`
- `--` line comments and `/* ... */` block comments are allowed/ignored
- single-quoted ('...'), double-quoted ("..."), and backtick (`...`) quoted
  values/identifiers are respected, so semicolons inside them do not split
- no DELIMITER changes, stored procedures/triggers with internal semicolons,
  or vendor-specific dollar-quoted blocks
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.config import Config

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "db" / "migrations"
INITIAL_MIGRATION = MIGRATIONS_DIR / "001_create_investigation_snapshots.sql"
OWNERSHIP_MIGRATION = MIGRATIONS_DIR / "002_add_users_and_ownership.sql"


def _require_pymysql():
    try:
        import pymysql  # type: ignore
        from pymysql.cursors import DictCursor  # type: ignore
    except ModuleNotFoundError as exc:  # pragma: no cover - depends on local env
        raise ModuleNotFoundError(
            "PyMySQL is required for database features. Install backend dependencies with "
            "`pip install -r requirements.txt`."
        ) from exc
    return pymysql, DictCursor


def get_db_config() -> dict[str, Any]:
    """Return PyMySQL connection kwargs from explicit DB_* config.

    DB_* values are validated when requested so invalid config does not break
    application import/startup paths that do not use the database.
    """
    pymysql, DictCursor = _require_pymysql()
    cfg = Config.db_config()
    connection_kwargs: dict[str, Any] = {
        "host": cfg["host"],
        "port": cfg["port"],
        "user": cfg["user"],
        "password": cfg["password"],
        "database": cfg["database"],
        "charset": cfg["charset"],
        "cursorclass": DictCursor,
        "autocommit": False,
        "connect_timeout": cfg["connect_timeout"],
        "read_timeout": cfg["read_timeout"],
        "write_timeout": cfg["write_timeout"],
    }
    if "ssl" in cfg:
        connection_kwargs["ssl"] = cfg["ssl"]
    return connection_kwargs


def get_connection(*, config: dict[str, Any] | None = None):
    """Open a new MySQL connection. Caller is responsible for closing it."""
    pymysql, _DictCursor = _require_pymysql()
    return pymysql.connect(**(config or get_db_config()))


def _split_sql_statements(sql: str) -> list[str]:
    """Split a simple migration file into executable statements.

    Supports the documented minimal migration format: semicolon-delimited
    statements with `--`/`/* */` comments and quoted strings/identifiers.
    """
    statements: list[str] = []
    current: list[str] = []
    in_single = False
    in_double = False
    in_backtick = False
    in_line_comment = False
    in_block_comment = False
    i = 0
    length = len(sql)

    while i < length:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < length else ""

        if in_line_comment:
            if ch in "\r\n":
                in_line_comment = False
                current.append(ch)
            i += 1
            continue

        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 2
            else:
                i += 1
            continue

        if in_single:
            current.append(ch)
            if ch == "\\":
                if nxt:
                    current.append(nxt)
                    i += 2
                    continue
            elif ch == "'" and nxt == "'":
                current.append(nxt)
                i += 2
                continue
            elif ch == "'":
                in_single = False
            i += 1
            continue

        if in_double:
            current.append(ch)
            if ch == "\\":
                if nxt:
                    current.append(nxt)
                    i += 2
                    continue
            elif ch == '"' and nxt == '"':
                current.append(nxt)
                i += 2
                continue
            elif ch == '"':
                in_double = False
            i += 1
            continue

        if in_backtick:
            current.append(ch)
            if ch == "`" and nxt == "`":
                current.append(nxt)
                i += 2
                continue
            if ch == "`":
                in_backtick = False
            i += 1
            continue

        # Outside quotes/comments.
        if ch == "-" and nxt == "-":
            # MySQL treats "-- " as a comment; accept line-start/end as well.
            prev = sql[i - 1] if i > 0 else " "
            nxt2 = sql[i + 2] if i + 2 < length else " "
            if prev.isspace() and (nxt2.isspace() or nxt2 == ""):
                in_line_comment = True
                i += 2
                continue
        if ch == "#":
            in_line_comment = True
            i += 1
            continue
        if ch == "/" and nxt == "*":
            in_block_comment = True
            i += 2
            continue
        if ch == "'":
            in_single = True
            current.append(ch)
            i += 1
            continue
        if ch == '"':
            in_double = True
            current.append(ch)
            i += 1
            continue
        if ch == "`":
            in_backtick = True
            current.append(ch)
            i += 1
            continue
        if ch == ";":
            statement = "".join(current).strip()
            if statement:
                statements.append(statement)
            current = []
            i += 1
            continue

        current.append(ch)
        i += 1

    tail = "".join(current).strip()
    if tail:
        statements.append(tail)
    return statements


def init_db(*, connection=None, migration_path: Path = INITIAL_MIGRATION) -> list[str]:
    """Apply the handwritten initial migration explicitly.

    Returns the executed SQL statements (useful for tests). Creates tables if
    they do not exist; it never drops or rewrites snapshot rows.
    """
    sql = Path(migration_path).read_text(encoding="utf-8")
    statements = _split_sql_statements(sql)
    if not statements:
        return []

    owns_connection = connection is None
    conn = connection or get_connection()
    try:
        with conn.cursor() as cursor:
            for statement in statements:
                cursor.execute(statement)
        conn.commit()
        return statements
    except Exception:
        conn.rollback()
        raise
    finally:
        if owns_connection:
            conn.close()


def init_db_migrations(*, connection=None) -> list[str]:
    """Apply the initial and user-ownership migrations in order, once.

    Never drops tables or deletes snapshot rows. Use explicitly during setup.
    """
    owns_connection = connection is None
    conn = connection or get_connection()
    try:
        executed: list[str] = []
        for path in (INITIAL_MIGRATION, OWNERSHIP_MIGRATION):
            sql = Path(path).read_text(encoding="utf-8")
            statements = _split_sql_statements(sql)
            with conn.cursor() as cursor:
                for statement in statements:
                    cursor.execute(statement)
            executed.extend(statements)
        conn.commit()
        return executed
    except Exception:
        conn.rollback()
        raise
    finally:
        if owns_connection:
            conn.close()