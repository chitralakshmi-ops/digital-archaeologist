"""Unit tests for core repository evidence collection using a fake GitHub client."""

import base64
import json

import pytest

from app.services.collector import collect_core_evidence
from app.services.github_client import (
    GitHubClientError,
    GitHubNotFoundError,
    GitHubRateLimitError,
    GitHubResponse,
)
from app.services.repo_url import RepoRef

REPO_REF = RepoRef(owner="psf", repo="requests", url="https://github.com/psf/requests")


class FakeClient:
    """Records requested paths and returns queued responses or errors."""

    def __init__(self, *results):
        self.results = list(results)
        self.paths = []

    def get(self, path, params=None):
        self.paths.append(path)
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return GitHubResponse(
            data=result,
            headers={},
            url=f"https://api.github.com{path}",
            status_code=200,
        )


def repo_data():
    return {
        "description": "HTTP for Humans",
        "default_branch": "main",
        "language": "Python",
        "license": {"name": "Apache License 2.0", "spdx_id": "Apache-2.0"},
        "stargazers_count": 50000,
        "forks_count": 9000,
        "subscribers_count": 3000,
        "open_issues_count": 12,
        "created_at": "2011-01-01T00:00:00Z",
        "updated_at": "2024-01-02T00:00:00Z",
        "pushed_at": "2024-01-01T00:00:00Z",
        "archived": False,
        "disabled": False,
        "fork": False,
        "homepage": "https://requests.readthedocs.io",
        "topics": ["http", "python"],
    }


def readme_data(content_bytes=b"# Requests\n"):
    return {
        "content": base64.b64encode(content_bytes).decode("ascii"),
        "encoding": "base64",
        "html_url": "https://github.com/psf/requests/blob/main/README.md",
    }


def test_collect_core_evidence_returns_raw_fields_and_sources():
    client = FakeClient(repo_data(), readme_data(), {"Python": 12345})
    evidence = collect_core_evidence(REPO_REF, client=client)

    assert client.paths == [
        "/repos/psf/requests",
        "/repos/psf/requests/readme",
        "/repos/psf/requests/languages",
    ]
    repo = evidence["repository"]
    assert repo["owner"] == "psf"
    assert repo["repo"] == "requests"
    assert repo["url"] == "https://github.com/psf/requests"
    assert repo["source_api_url"] == "https://api.github.com/repos/psf/requests"
    assert repo["collected_at"]
    assert repo["description"] == "HTTP for Humans"
    assert repo["default_branch"] == "main"
    assert repo["language"] == "Python"
    assert repo["license"] == {"name": "Apache License 2.0", "spdx_id": "Apache-2.0"}
    assert repo["stars"] == 50000
    assert repo["forks"] == 9000
    assert repo["watchers"] == 3000
    assert repo["open_issues_count"] == 12
    assert repo["archived"] is False
    assert repo["topics"] == ["http", "python"]

    assert evidence["readme"]["present"] is True
    assert evidence["readme"]["content"] == "# Requests\n"
    assert evidence["readme"]["html_url"].endswith("README.md")
    assert evidence["languages"]["available"] is True
    assert evidence["languages"]["bytes_by_language"] == {"Python": 12345}
    assert evidence["sources"] == [
        "https://api.github.com/repos/psf/requests",
        "https://api.github.com/repos/psf/requests/readme",
        "https://api.github.com/repos/psf/requests/languages",
    ]
    assert evidence["partial"] is False
    assert evidence["unavailable_sections"] == []
    assert "No analysis" in evidence["note"]
    for forbidden_key in ("findings", "roadmap", "score"):
        assert forbidden_key not in evidence


def test_missing_readme_is_recorded_as_evidence_not_partial():
    client = FakeClient(repo_data(), GitHubNotFoundError("not found", status_code=404), {"Python": 10})
    evidence = collect_core_evidence(REPO_REF, client=client)

    assert evidence["readme"]["present"] is False
    assert evidence["readme"]["reason"] == "not_found"
    assert evidence["readme"]["source_api_url"] == "https://api.github.com/repos/psf/requests/readme"
    assert evidence["partial"] is False
    assert evidence["unavailable_sections"] == []


def test_malformed_base64_readme_marked_unavailable_without_raw_content():
    secret = "ghp_raw_readme_content_secret"
    client = FakeClient(
        repo_data(),
        {"content": secret, "encoding": "base64"},
        {"Python": 10},
    )
    evidence = collect_core_evidence(REPO_REF, client=client)

    assert evidence["readme"]["present"] is False
    assert evidence["readme"]["reason"] == "invalid_content"
    assert evidence["partial"] is True
    assert evidence["unavailable_sections"] == ["readme"]
    assert secret not in json.dumps(evidence)


def test_invalid_utf8_readme_marked_unavailable():
    client = FakeClient(repo_data(), readme_data(b"\xff\xfe"), {"Python": 10})
    evidence = collect_core_evidence(REPO_REF, client=client)

    assert evidence["readme"]["present"] is False
    assert evidence["readme"]["reason"] == "invalid_content"
    assert evidence["partial"] is True


def test_unsupported_encoding_readme_marked_unavailable():
    client = FakeClient(
        repo_data(),
        {"content": "plain text", "encoding": "utf-8"},
        {"Python": 10},
    )
    evidence = collect_core_evidence(REPO_REF, client=client)

    assert evidence["readme"]["present"] is False
    assert evidence["readme"]["reason"] == "unsupported_encoding"
    assert evidence["partial"] is True


def test_readme_error_text_never_appears_in_result():
    client = FakeClient(
        repo_data(),
        GitHubClientError("ghp_error_text_secret", code="network_error"),
        {"Python": 10},
    )
    evidence = collect_core_evidence(REPO_REF, client=client)

    assert evidence["readme"]["reason"] == "github_unavailable"
    assert "ghp_error_text_secret" not in json.dumps(evidence)


def test_languages_failure_marks_partial():
    client = FakeClient(
        repo_data(),
        readme_data(),
        GitHubClientError("ghp_language_error_secret", code="network_error"),
    )
    evidence = collect_core_evidence(REPO_REF, client=client)

    assert evidence["languages"]["available"] is False
    assert evidence["languages"]["reason"] == "github_unavailable"
    assert evidence["partial"] is True
    assert evidence["unavailable_sections"] == ["languages"]
    assert "ghp_language_error_secret" not in json.dumps(evidence)


def test_rate_limit_on_optional_section_is_fatal():
    client = FakeClient(
        repo_data(),
        GitHubRateLimitError("ghp_rate_limit_secret", status_code=429),
    )
    with pytest.raises(GitHubRateLimitError):
        collect_core_evidence(REPO_REF, client=client)
    assert client.paths == ["/repos/psf/requests", "/repos/psf/requests/readme"]


def test_repository_metadata_failure_is_fatal():
    client = FakeClient(GitHubNotFoundError("not found", status_code=404))
    with pytest.raises(GitHubNotFoundError):
        collect_core_evidence(REPO_REF, client=client)
    assert client.paths == ["/repos/psf/requests"]


def test_non_dict_repository_response_raises_unexpected_response():
    client = FakeClient(["not", "a", "dict"])
    with pytest.raises(GitHubClientError) as exc_info:
        collect_core_evidence(REPO_REF, client=client)
    assert exc_info.value.code == "unexpected_response"


def test_non_dict_optional_responses_are_marked_unavailable():
    client = FakeClient(repo_data(), ["not", "a", "readme"], ["not", "languages"])
    evidence = collect_core_evidence(REPO_REF, client=client)

    assert evidence["readme"]["present"] is False
    assert evidence["readme"]["reason"] == "unexpected_response"
    assert evidence["languages"]["available"] is False
    assert evidence["languages"]["reason"] == "unexpected_response"
    assert evidence["partial"] is True
    assert evidence["unavailable_sections"] == ["readme", "languages"]
