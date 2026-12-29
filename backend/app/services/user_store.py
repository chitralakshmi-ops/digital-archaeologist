"""User account storage (MySQL, parameterized SQL only)."""

from __future__ import annotations

from typing import Any

from app.db import get_connection


class UsernameTaken(Exception):
    """Raised when a username is already registered."""


def _user_from_row(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    return {
        "id": int(row["id"]),
        "username": str(row["username"]),
        "password_hash": row.get("password_hash"),
        "is_admin": bool(row.get("is_admin")),
        "created_at": row.get("created_at"),
    }


def create_user(
    username: str,
    password_hash: str,
    *,
    is_admin: bool = False,
    connection=None,
) -> dict[str, Any]:
    """Insert one user; raises UsernameTaken on duplicate username."""
    owns_connection = connection is None
    conn = connection or get_connection()
    try:
        with conn.cursor() as cursor:
            try:
                cursor.execute(
                    """
                    INSERT INTO users (username, password_hash, is_admin)
                    VALUES (%s, %s, %s)
                    """,
                    (username, password_hash, 1 if is_admin else 0),
                )
            except Exception as err:
                # Duplicate key (1062) is the only expected write conflict.
                if getattr(err, "args", (None,))[0] == 1062:
                    raise UsernameTaken("Username is already registered.") from err
                raise
            user_id = int(cursor.lastrowid)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        if owns_connection:
            conn.close()

    return {
        "id": user_id,
        "username": username,
        "password_hash": password_hash,
        "is_admin": bool(is_admin),
    }


def get_user_by_username(username: str, *, connection=None) -> dict[str, Any] | None:
    owns_connection = connection is None
    conn = connection or get_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT id, username, password_hash, is_admin, created_at FROM users WHERE username = %s LIMIT 1",
                (username,),
            )
            row = cursor.fetchone()
    finally:
        if owns_connection:
            conn.close()
    return _user_from_row(row)


def get_user_by_id(user_id: int, *, connection=None) -> dict[str, Any] | None:
    owns_connection = connection is None
    conn = connection or get_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT id, username, password_hash, is_admin, created_at FROM users WHERE id = %s LIMIT 1",
                (user_id,),
            )
            row = cursor.fetchone()
    finally:
        if owns_connection:
            conn.close()
    return _user_from_row(row)


def update_admin_credentials(
    username: str,
    password_hash: str,
    *,
    connection=None,
) -> dict[str, Any]:
    """Create or update the designated admin account (bootstrap use only)."""
    existing = get_user_by_username(username, connection=connection)
    if existing is None:
        return create_user(username, password_hash, is_admin=True, connection=connection)

    owns_connection = connection is None
    conn = connection or get_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                "UPDATE users SET password_hash = %s, is_admin = 1 WHERE id = %s",
                (password_hash, existing["id"]),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        if owns_connection:
            conn.close()

    return {**existing, "password_hash": password_hash, "is_admin": True}


def assign_orphan_snapshots(admin_user_id: int, *, connection=None) -> int:
    """Assign existing ownerless snapshots to the admin account (one-time).

    Only fills NULL owner_user_id values; never alters snapshot_json or deletes
    any row. Returns the number of rows assigned.
    """
    owns_connection = connection is None
    conn = connection or get_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                "UPDATE investigation_snapshots SET owner_user_id = %s WHERE owner_user_id IS NULL",
                (int(admin_user_id),),
            )
            affected = int(cursor.rowcount or 0)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        if owns_connection:
            conn.close()
    return affected
