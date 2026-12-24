"""Collect bounded activity evidence for a public GitHub repository.

Covers recent commits, issues, pull requests, contributors, releases, tags, and
a rate-limit snapshot. Every section records its source URL, collection time,
pagination bounds, and truncation flag. Observations are kept separate from
conclusions: no scores, findings, or claims about why work stopped.
"""

from __future__ import annotations

from typing import Any, Callable
from urllib.parse import urlencode

from app.services.collector import (
    is_fatal_github_error,
    repo_path,
    safe_unavailable_reason,
    source_url,
    utc_now,
)
from app.services.github_client import (
    GitHubClient,
    GitHubClientError,
    GitHubRateLimitError,
    PagedResult,
)
from app.services.repo_url import RepoRef

PER_PAGE = 30
MAX_PAGES = 2
RATE_LIMIT_SOURCE = "https://api.github.com/rate_limit"
RATE_LIMIT_PATH = "/rate_limit"


def _nested(obj: Any, *keys: str) -> Any:
    """Read a nested value without assuming intermediate objects are dicts."""
    current = obj
    for key in keys:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def _login(user: Any) -> str | None:
    return user.get("login") if isinstance(user, dict) else None


def _build_source(base: str, params: dict[str, Any] | None = None) -> str:
    return f"{base}?{urlencode(params)}" if params else base


def _base_section(source: str, collected_at: str, empty_shape: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    section: dict[str, Any] = {
        "source_api_url": source,
        "collected_at": collected_at,
        "status": "ok",
        "pages_fetched": 0,
        "truncated": False,
    }
    section.update(empty_shape())
    return section


def _mark_unavailable(section: dict[str, Any], reason: str) -> dict[str, Any]:
    section["status"] = "unavailable"
    section["reason"] = reason
    return section


def _normalize_commit(item: dict[str, Any]) -> dict[str, Any] | None:
    commit = item.get("commit")
    if not isinstance(commit, dict):
        return None
    return {
        "sha": item.get("sha"),
        "message": commit.get("message"),
        "authored_at": _nested(commit, "author", "date"),
        "committed_at": _nested(commit, "committer", "date"),
        "author_login": _login(item.get("author")),
        "author_name": _nested(commit, "author", "name"),
        "html_url": item.get("html_url"),
    }


def _normalize_issue(item: dict[str, Any]) -> dict[str, Any] | None:
    # GitHub's /issues endpoint includes pull requests; keep only true issues.
    if "pull_request" in item:
        return None
    return {
        "number": item.get("number"),
        "title": item.get("title"),
        "state": item.get("state"),
        "created_at": item.get("created_at"),
        "updated_at": item.get("updated_at"),
        "closed_at": item.get("closed_at"),
        "author_login": _login(item.get("user")),
        "html_url": item.get("html_url"),
        "comments": item.get("comments"),
    }


def _normalize_pull_request(item: dict[str, Any]) -> dict[str, Any] | None:
    return {
        "number": item.get("number"),
        "title": item.get("title"),
        "state": item.get("state"),
        "created_at": item.get("created_at"),
        "updated_at": item.get("updated_at"),
        "closed_at": item.get("closed_at"),
        "merged_at": item.get("merged_at"),
        "draft": item.get("draft"),
        "author_login": _login(item.get("user")),
        "html_url": item.get("html_url"),
    }


def _normalize_contributor(item: dict[str, Any]) -> dict[str, Any] | None:
    return {
        "login": item.get("login"),
        "id": item.get("id"),
        "contributions": item.get("contributions"),
        "html_url": item.get("html_url"),
        "type": item.get("type"),
    }


def _normalize_release(item: dict[str, Any]) -> dict[str, Any] | None:
    return {
        "tag_name": item.get("tag_name"),
        "name": item.get("name"),
        "draft": item.get("draft"),
        "prerelease": item.get("prerelease"),
        "created_at": item.get("created_at"),
        "published_at": item.get("published_at"),
        "html_url": item.get("html_url"),
        "author_login": _login(item.get("author")),
    }


def _normalize_tag(item: dict[str, Any]) -> dict[str, Any] | None:
    return {
        "name": item.get("name"),
        "commit_sha": _nested(item, "commit", "sha"),
        "tarball_url": item.get("tarball_url"),
    }


def _empty_items() -> dict[str, Any]:
    return {"items": []}


def _empty_buckets() -> dict[str, Any]:
    return {"open": [], "closed": [], "counts": {"open": 0, "closed": 0}}


def _bucket_by_state(items: list[dict[str, Any]]) -> dict[str, Any]:
    open_items = [item for item in items if item.get("state") == "open"]
    closed_items = [item for item in items if item.get("state") == "closed"]
    return {
        "open": open_items,
        "closed": closed_items,
        "counts": {"open": len(open_items), "closed": len(closed_items)},
    }


def _unavailable_reason(error: GitHubClientError, *, allow_computing: bool) -> str:
    """Classify an error using only code and status_code, never error text."""
    # GitHub returns an empty 202 while computing contributors; get_all turns
    # that empty body into unexpected_response with status_code=202.
    # Malformed JSON raises invalid_response instead and is NOT classified here.
    if allow_computing and error.code == "unexpected_response" and error.status_code == 202:
        return "computing"
    # GitHub commonly returns 409 for empty/unborn repositories (no assertion about cause).
    if error.status_code == 409:
        return "github_conflict"
    if error.code == "unexpected_response":
        return "unexpected_response"
    return safe_unavailable_reason(error)


def _fetch_list_section(
    client: GitHubClient,
    *,
    path: str,
    params: dict[str, Any] | None,
    source: str,
    collected_at: str,
    normalize: Callable[[dict[str, Any]], dict[str, Any] | None],
    empty_shape: Callable[[], dict[str, Any]],
    allow_computing: bool = False,
) -> dict[str, Any]:
    section = _base_section(source, collected_at, empty_shape)
    try:
        paged: PagedResult = client.get_all(path, params=params, max_pages=MAX_PAGES)
    except GitHubClientError as error:
        if is_fatal_github_error(error):
            raise
        return _mark_unavailable(section, _unavailable_reason(error, allow_computing=allow_computing))

    section["pages_fetched"] = paged.pages_fetched
    section["truncated"] = paged.truncated

    items: list[dict[str, Any]] = []
    for raw_item in paged.items:
        if not isinstance(raw_item, dict):
            return _mark_unavailable(section, "unexpected_response")
        normalized = normalize(raw_item)
        if normalized is not None:
            items.append(normalized)

    if "open" in section:
        section.update(_bucket_by_state(items))
    else:
        section["items"] = items
    return section


def _fetch_rate_limit_snapshot(client: GitHubClient, collected_at: str) -> dict[str, Any]:
    section = _base_section(RATE_LIMIT_SOURCE, collected_at, lambda: {"core": {}})
    try:
        response = client.get(RATE_LIMIT_PATH)
    except GitHubClientError as error:
        if is_fatal_github_error(error):
            raise
        return _mark_unavailable(section, safe_unavailable_reason(error))

    core = _nested(response.data, "resources", "core")
    if not isinstance(core, dict):
        return _mark_unavailable(section, "unexpected_response")

    snapshot = {
        key: core[key]
        for key in ("limit", "remaining", "reset")
        if isinstance(core.get(key), int) and not isinstance(core.get(key), bool)
    }
    if "remaining" not in snapshot:
        return _mark_unavailable(section, "unexpected_response")

    section["core"] = snapshot
    return section


def collect_activity_evidence(
    repo_ref: RepoRef,
    *,
    client: GitHubClient,
    default_branch: str | None = None,
) -> dict[str, Any]:
    """Fetch bounded activity sections using one shared GitHubClient.

    Missing/empty resources and non-fatal failures are recorded as static
    reasons; fatal GitHub errors propagate to the centralized API handler.
    """
    collected_at = utc_now()
    base_source = source_url(repo_ref)
    base_path = repo_path(repo_ref)

    snapshot = _fetch_rate_limit_snapshot(client, collected_at)
    if snapshot["status"] == "ok" and snapshot["core"].get("remaining") == 0:
        raise GitHubRateLimitError(
            "GitHub API rate limit reached. Wait until the reset time before retrying.",
            status_code=403,
            reset_at=snapshot["core"].get("reset"),
        )

    commit_params: dict[str, Any] = {"per_page": PER_PAGE}
    if default_branch:
        commit_params["sha"] = default_branch
    list_params = {
        "state": "all",
        "sort": "updated",
        "direction": "desc",
        "per_page": PER_PAGE,
    }
    per_page_params = {"per_page": PER_PAGE}

    sections: dict[str, Any] = {"rate_limit_snapshot": snapshot}
    sources = [snapshot["source_api_url"]]

    section_specs = [
        (
            "commits",
            "/commits",
            commit_params,
            _normalize_commit,
            _empty_items,
            False,
        ),
        (
            "issues",
            "/issues",
            list_params,
            _normalize_issue,
            _empty_buckets,
            False,
        ),
        (
            "pull_requests",
            "/pulls",
            list_params,
            _normalize_pull_request,
            _empty_buckets,
            False,
        ),
        (
            "contributors",
            "/contributors",
            per_page_params,
            _normalize_contributor,
            _empty_items,
            True,
        ),
        (
            "releases",
            "/releases",
            per_page_params,
            _normalize_release,
            _empty_items,
            False,
        ),
        (
            "tags",
            "/tags",
            per_page_params,
            _normalize_tag,
            _empty_items,
            False,
        ),
    ]

    for name, suffix, params, normalize, empty_shape, allow_computing in section_specs:
        source = _build_source(f"{base_source}{suffix}", params)
        sections[name] = _fetch_list_section(
            client,
            path=f"{base_path}{suffix}",
            params=params,
            source=source,
            collected_at=collected_at,
            normalize=normalize,
            empty_shape=empty_shape,
            allow_computing=allow_computing,
        )
        sources.append(source)

    # Observed absent/conflict states are evidence, not partial failures.
    non_partial_reasons = {"not_found", "github_conflict"}
    unavailable_sections = [
        f"activity.{name}"
        for name, section in sections.items()
        if section["status"] == "unavailable" and section.get("reason") not in non_partial_reasons
    ]

    return {
        "activity": sections,
        "sources": sources,
        "unavailable_sections": unavailable_sections,
        "partial": bool(unavailable_sections),
    }
