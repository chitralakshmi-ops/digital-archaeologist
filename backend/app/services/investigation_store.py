"""Persist and read immutable investigation snapshots (MySQL).

Milestone 6B:
- append-only INSERT + SELECT only
- parameterized SQL only
- no credential/raw DB error leakage to API responses
"""

from __future__ import annotations

import json
from typing import Any

from app.db import get_connection
from app.services.repo_url import RepoRef, parse_github_repo_url

SCHEMA_VERSION = 1
DEFAULT_LIST_LIMIT = 20
MAX_LIST_LIMIT = 50
SAVE_WARNING = "Investigation completed, but this report was not saved to your history."


def _require_owner(owner_user_id: Any) -> int:
    if isinstance(owner_user_id, bool):
        raise ValueError("owner_user_id is required.")
    try:
        value = int(owner_user_id)
    except (TypeError, ValueError) as exc:
        raise ValueError("owner_user_id is required.") from exc
    if value < 1:
        raise ValueError("owner_user_id is required.")
    return value


def _safe_str(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def _normalize_repo_identity(owner: Any = None, repo: Any = None, url: Any = None) -> tuple[str, str] | None:
    """Return normalized (owner_key, repo_key) or None when unavailable."""
    if isinstance(url, str) and url.strip():
        ref, err = parse_github_repo_url(url)
        if err is None and ref is not None:
            return ref.identity_key

    if isinstance(owner, str) and isinstance(repo, str) and owner.strip() and repo.strip():
        ref, err = parse_github_repo_url(f"https://github.com/{owner.strip()}/{repo.strip()}")
        if err is None and ref is not None:
            return ref.identity_key
    return None


def _metadata_from_report(repo_ref: RepoRef, report: dict[str, Any]) -> dict[str, Any]:
    repository = report.get("repository") if isinstance(report.get("repository"), dict) else {}
    repo_identity = _normalize_repo_identity(
        owner=repository.get("owner"),
        repo=repository.get("repo"),
        url=repository.get("url"),
    )
    # Fall back to validated request identity (already normalized by parser).
    owner_key, repo_key = repo_identity or repo_ref.identity_key

    target_owner = _safe_str(repository.get("owner")) or repo_ref.owner
    target_repo = _safe_str(repository.get("repo")) or repo_ref.repo
    repo_url = _safe_str(repository.get("url")) or repo_ref.url

    archived = repository.get("archived")
    disabled = repository.get("disabled")

    return {
        "repo_owner": owner_key,
        "repo_name": repo_key,
        "repo_url": repo_url,
        "target_owner": target_owner,
        "target_repo": target_repo,
        "default_branch": _safe_str(repository.get("default_branch")),
        "repository_archived": archived if isinstance(archived, bool) else None,
        "repository_disabled": disabled if isinstance(disabled, bool) else None,
        "repository_pushed_at": _safe_str(repository.get("pushed_at")),
        "source_collected_at": _safe_str(report.get("collected_at")),
        "partial": bool(report.get("partial") is True),
        "schema_version": SCHEMA_VERSION,
    }


def save_snapshot(
    repo_ref: RepoRef,
    report: dict[str, Any],
    *,
    owner_user_id: Any,
    connection=None,
) -> dict[str, Any]:
    """Insert an immutable snapshot owned by one user and return DB metadata.

    The full report payload is stored as JSON before any DB metadata is added
    to the API response.
    """
    owner_id = _require_owner(owner_user_id)
    metadata = _metadata_from_report(repo_ref, report)
    payload = json.dumps(report, ensure_ascii=False, separators=(",", ":"))

    owns_connection = connection is None
    conn = connection or get_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO investigation_snapshots (
                    owner_user_id,
                    repo_owner, repo_name, repo_url,
                    target_owner, target_repo, default_branch,
                    repository_archived, repository_disabled, repository_pushed_at,
                    source_collected_at, partial, schema_version, snapshot_json
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    owner_id,
                    metadata["repo_owner"],
                    metadata["repo_name"],
                    metadata["repo_url"],
                    metadata["target_owner"],
                    metadata["target_repo"],
                    metadata["default_branch"],
                    metadata["repository_archived"],
                    metadata["repository_disabled"],
                    metadata["repository_pushed_at"],
                    metadata["source_collected_at"],
                    1 if metadata["partial"] else 0,
                    metadata["schema_version"],
                    payload,
                ),
            )
            snapshot_id = int(cursor.lastrowid)
            cursor.execute(
                """
                SELECT id, created_at
                FROM investigation_snapshots
                WHERE id = %s
                """,
                (snapshot_id,),
            )
            row = cursor.fetchone() or {}
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        if owns_connection:
            conn.close()

    created_at = row.get("created_at")
    return {
        "snapshot_id": snapshot_id,
        "saved_at": created_at.isoformat() if hasattr(created_at, "isoformat") else created_at,
    }


def _coerce_limit(value: Any) -> int:
    if value is None or value == "":
        return DEFAULT_LIST_LIMIT
    try:
        limit = int(value)
    except (TypeError, ValueError):
        return DEFAULT_LIST_LIMIT
    if limit < 1:
        return DEFAULT_LIST_LIMIT
    return min(limit, MAX_LIST_LIMIT)


def list_snapshots(
    *,
    owner_user_id: Any,
    owner: Any = None,
    repo: Any = None,
    url: Any = None,
    limit: Any = None,
    connection=None,
) -> list[dict[str, Any]]:
    """List one user's recent snapshot metadata (no full JSON payload)."""
    owner_id = _require_owner(owner_user_id)
    normalized_limit = _coerce_limit(limit)
    repo_identity = _normalize_repo_identity(owner=owner, repo=repo, url=url)

    conditions = ["owner_user_id = %s"]
    params: list[Any] = [owner_id]
    if repo_identity is not None:
        conditions.extend(["repo_owner = %s", "repo_name = %s"])
        params.extend([repo_identity[0], repo_identity[1]])
    where = "WHERE " + " AND ".join(conditions)

    sql = f"""
        SELECT
            id, created_at, repo_owner, repo_name, repo_url,
            target_owner, target_repo, default_branch,
            repository_archived, repository_disabled, repository_pushed_at,
            source_collected_at, partial, schema_version
        FROM investigation_snapshots
        {where}
        ORDER BY created_at DESC, id DESC
        LIMIT %s
    """
    params.append(normalized_limit)

    owns_connection = connection is None
    conn = connection or get_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(sql, tuple(params))
            rows = cursor.fetchall() or []
    finally:
        if owns_connection:
            conn.close()

    items: list[dict[str, Any]] = []
    for row in rows:
        created_at = row.get("created_at")
        items.append(
            {
                "snapshot_id": int(row["id"]),
                "created_at": created_at.isoformat() if hasattr(created_at, "isoformat") else created_at,
                "repo_owner": row.get("repo_owner"),
                "repo_name": row.get("repo_name"),
                "repo_url": row.get("repo_url"),
                "target_owner": row.get("target_owner"),
                "target_repo": row.get("target_repo"),
                "default_branch": row.get("default_branch"),
                "repository_archived": row.get("repository_archived"),
                "repository_disabled": row.get("repository_disabled"),
                "repository_pushed_at": row.get("repository_pushed_at"),
                "source_collected_at": row.get("source_collected_at"),
                "partial": bool(row.get("partial")),
                "schema_version": row.get("schema_version"),
            }
        )
    return items


def get_snapshot(snapshot_id: Any, *, owner_user_id: Any, connection=None) -> dict[str, Any] | None:
    """Return one user's stored metadata + exact saved report payload."""
    owner_id = _require_owner(owner_user_id)
    try:
        snapshot_id_int = int(snapshot_id)
    except (TypeError, ValueError):
        return None
    if snapshot_id_int < 1:
        return None

    owns_connection = connection is None
    conn = connection or get_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    id, created_at, repo_owner, repo_name, repo_url,
                    target_owner, target_repo, default_branch,
                    repository_archived, repository_disabled, repository_pushed_at,
                    source_collected_at, partial, schema_version, snapshot_json
                FROM investigation_snapshots
                WHERE id = %s AND owner_user_id = %s
                LIMIT 1
                """,
                (snapshot_id_int, owner_id),
            )
            row = cursor.fetchone()
    finally:
        if owns_connection:
            conn.close()

    if not row:
        return None

    payload = row.get("snapshot_json")
    if isinstance(payload, str):
        report = json.loads(payload)
    else:
        report = payload
    created_at = row.get("created_at")
    return {
        "snapshot_id": int(row["id"]),
        "saved_at": created_at.isoformat() if hasattr(created_at, "isoformat") else created_at,
        "repo_owner": row.get("repo_owner"),
        "repo_name": row.get("repo_name"),
        "repo_url": row.get("repo_url"),
        "target_owner": row.get("target_owner"),
        "target_repo": row.get("target_repo"),
        "default_branch": row.get("default_branch"),
        "repository_archived": row.get("repository_archived"),
        "repository_disabled": row.get("repository_disabled"),
        "repository_pushed_at": row.get("repository_pushed_at"),
        "source_collected_at": row.get("source_collected_at"),
        "partial": bool(row.get("partial")),
        "schema_version": row.get("schema_version"),
        "report": report,
    }