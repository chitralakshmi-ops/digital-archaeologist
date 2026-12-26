"""Collect bounded direct-fork evidence for a public GitHub repository.

Collects only direct forks (one repository listing) with bounded pagination.
No recursive traversal, no extra per-fork API calls, and no scoring/claims.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from app.services.collector import (
    is_fatal_github_error,
    repo_path,
    safe_unavailable_reason,
    source_url,
    utc_now,
)
from app.services.github_client import GitHubClient, GitHubClientError, PagedResult
from app.services.repo_url import RepoRef

PER_PAGE = 30
MAX_PAGES = 2


def _build_source(base: str, params: dict[str, Any] | None = None) -> str:
    return f"{base}?{urlencode(params)}" if params else base


def _unavailable_reason(error: GitHubClientError) -> str:
    """Classify an error using only code and status_code, never error text."""
    # GitHub commonly returns 409 for empty/unborn repositories.
    if error.status_code == 409:
        return "github_conflict"
    if error.code == "unexpected_response":
        return "unexpected_response"
    return safe_unavailable_reason(error)


def _normalize_fork(item: dict[str, Any]) -> dict[str, Any]:
    """Extract only observable fork fields; missing/invalid values stay None."""
    owner = item.get("owner")
    archived = item.get("archived")
    stars = item.get("stargazers_count")
    forks_count = item.get("forks_count")
    return {
        "owner": owner.get("login") if isinstance(owner, dict) else None,
        "repo": item.get("name"),
        "full_name": item.get("full_name"),
        "url": item.get("html_url"),
        "source_api_url": item.get("url"),
        "created_at": item.get("created_at"),
        "pushed_at": item.get("pushed_at"),
        "archived": archived if isinstance(archived, bool) else None,
        "stars": stars if isinstance(stars, int) and not isinstance(stars, bool) and stars >= 0 else None,
        "forks": forks_count if isinstance(forks_count, int) and not isinstance(forks_count, bool) and forks_count >= 0 else None,
    }


def collect_fork_evidence(
    repo_ref: RepoRef,
    *,
    client: GitHubClient,
) -> dict[str, Any]:
    """Fetch bounded direct-fork evidence using one shared GitHubClient.

    Missing/unreadable fork data is recorded as a static reason; fatal GitHub
    errors propagate to the centralized API handler.
    """
    collected_at = utc_now()
    params: dict[str, Any] = {"per_page": PER_PAGE, "sort": "newest"}
    path = repo_path(repo_ref, "/forks")
    source = _build_source(source_url(repo_ref, "/forks"), params)

    section: dict[str, Any] = {
        "source_api_url": source,
        "collected_at": collected_at,
        "status": "ok",
        "pages_fetched": 0,
        "truncated": False,
        "items": [],
    }

    try:
        paged: PagedResult = client.get_all(path, params=params, max_pages=MAX_PAGES)
    except GitHubClientError as error:
        if is_fatal_github_error(error):
            raise
        section["status"] = "unavailable"
        section["reason"] = _unavailable_reason(error)
        unavailable_sections = [] if section["reason"] in {"not_found", "github_conflict"} else ["forks"]
        return {
            "forks": section,
            "sources": [source],
            "unavailable_sections": unavailable_sections,
            "partial": bool(unavailable_sections),
        }

    section["pages_fetched"] = paged.pages_fetched
    section["truncated"] = paged.truncated

    items: list[dict[str, Any]] = []
    for raw_item in paged.items:
        if not isinstance(raw_item, dict):
            section["status"] = "unavailable"
            section["reason"] = "unexpected_response"
            section["items"] = []
            return {
                "forks": section,
                "sources": [source],
                "unavailable_sections": ["forks"],
                "partial": True,
            }
        items.append(_normalize_fork(raw_item))

    section["items"] = items
    return {
        "forks": section,
        "sources": [source],
        "unavailable_sections": [],
        "partial": False,
    }
