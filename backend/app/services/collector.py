"""Collect raw, observable evidence for a public GitHub repository.

This is evidence collection only: no findings, scores, roadmap, or claims about
why a repository became inactive. Missing files and failed optional reads are
recorded explicitly instead of being guessed.
"""

from __future__ import annotations

import base64
import binascii
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

from app.services.github_client import (
    GitHubClient,
    GitHubClientError,
    GitHubNotFoundError,
)
from app.services.repo_url import RepoRef


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def repo_path(repo_ref: RepoRef, suffix: str = "") -> str:
    owner = quote(repo_ref.owner, safe="")
    repo = quote(repo_ref.repo, safe="")
    return f"/repos/{owner}/{repo}{suffix}"


def source_url(repo_ref: RepoRef, suffix: str = "") -> str:
    return f"https://api.github.com{repo_path(repo_ref, suffix)}"


def is_fatal_github_error(error: GitHubClientError) -> bool:
    """Rate limits, auth failures, and unsafe responses must stop the whole run."""
    return error.code in {"rate_limit", "auth_error", "unsafe_url", "unsafe_redirect"}


def safe_unavailable_reason(error: GitHubClientError) -> str:
    """Map an error to a static, safe reason string (never includes error text)."""
    if isinstance(error, GitHubNotFoundError):
        return "not_found"
    if error.code == "rate_limit":
        return "github_rate_limit"
    if error.code == "timeout":
        return "github_timeout"
    if error.code == "invalid_response":
        return "invalid_response"
    return "github_unavailable"


def _fetch_readme(client: GitHubClient, repo_ref: RepoRef, collected_at: str) -> dict[str, Any]:
    source = source_url(repo_ref, "/readme")
    result: dict[str, Any] = {
        "present": False,
        "source_api_url": source,
        "collected_at": collected_at,
    }
    try:
        response = client.get(repo_path(repo_ref, "/readme"))
    except GitHubClientError as error:
        if is_fatal_github_error(error):
            raise
        result["reason"] = safe_unavailable_reason(error)
        return result

    data = response.data
    if not isinstance(data, dict):
        result["reason"] = "unexpected_response"
        return result

    content = data.get("content")
    if data.get("encoding") != "base64" or not isinstance(content, str):
        result["reason"] = "unsupported_encoding"
        return result

    try:
        text = base64.b64decode("".join(content.split()), validate=True).decode("utf-8")
    except (binascii.Error, ValueError, UnicodeDecodeError):
        result["reason"] = "invalid_content"
        return result

    result["present"] = True
    result["html_url"] = data.get("html_url")
    result["content"] = text
    return result


def _fetch_languages(client: GitHubClient, repo_ref: RepoRef, collected_at: str) -> dict[str, Any]:
    source = source_url(repo_ref, "/languages")
    result: dict[str, Any] = {
        "available": False,
        "source_api_url": source,
        "collected_at": collected_at,
    }
    try:
        response = client.get(repo_path(repo_ref, "/languages"))
    except GitHubClientError as error:
        if is_fatal_github_error(error):
            raise
        result["reason"] = safe_unavailable_reason(error)
        return result

    data = response.data
    if not isinstance(data, dict):
        result["reason"] = "unexpected_response"
        return result

    result["available"] = True
    result["bytes_by_language"] = data
    return result


def collect_core_evidence(
    repo_ref: RepoRef,
    client: GitHubClient | None = None,
) -> dict[str, Any]:
    """Fetch core metadata, README, and languages for one validated public repo.

    A failure to fetch repository metadata is fatal. Missing or unreadable
    optional sections are recorded as evidence and marked in partial/unavailable
    fields.
    """
    client = client or GitHubClient()
    collected_at = utc_now()
    repo_source = source_url(repo_ref)

    response = client.get(repo_path(repo_ref))
    raw = response.data
    if not isinstance(raw, dict):
        raise GitHubClientError(
            "Expected a repository object from GitHub.",
            code="unexpected_response",
        )

    license_info = raw.get("license")
    repository = {
        "owner": repo_ref.owner,
        "repo": repo_ref.repo,
        "url": repo_ref.url,
        "source_api_url": repo_source,
        "collected_at": collected_at,
        "description": raw.get("description"),
        "default_branch": raw.get("default_branch"),
        "language": raw.get("language"),
        "license": (
            {
                "name": license_info.get("name"),
                "spdx_id": license_info.get("spdx_id"),
            }
            if isinstance(license_info, dict)
            else None
        ),
        "stars": raw.get("stargazers_count"),
        "forks": raw.get("forks_count"),
        "watchers": raw.get("subscribers_count"),
        "open_issues_count": raw.get("open_issues_count"),
        "created_at": raw.get("created_at"),
        "updated_at": raw.get("updated_at"),
        "pushed_at": raw.get("pushed_at"),
        "archived": raw.get("archived"),
        "disabled": raw.get("disabled"),
        "fork": raw.get("fork"),
        "homepage": raw.get("homepage"),
        "topics": raw.get("topics"),
    }

    readme = _fetch_readme(client, repo_ref, collected_at)
    languages = _fetch_languages(client, repo_ref, collected_at)

    unavailable_sections = []
    # An observed 404 (absent file) is evidence, not a partial collection failure.
    if not readme.get("present") and readme.get("reason") != "not_found":
        unavailable_sections.append("readme")
    if not languages.get("available") and languages.get("reason") != "not_found":
        unavailable_sections.append("languages")

    return {
        "repository": repository,
        "readme": readme,
        "languages": languages,
        "sources": [repo_source, readme["source_api_url"], languages["source_api_url"]],
        "partial": bool(unavailable_sections),
        "unavailable_sections": unavailable_sections,
        "note": "Raw observable GitHub data only. No analysis is embedded in these raw fields; the additive assessment interprets this evidence separately with facts, indicators, assumptions, and limitations.",
    }
