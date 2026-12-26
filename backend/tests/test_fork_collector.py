"""Unit tests for bounded direct-fork evidence collection (mocked GitHub client)."""

import json

import pytest

from app.services.fork_collector import MAX_PAGES, PER_PAGE, collect_fork_evidence
from app.services.collector import source_url
from app.services.github_client import (
    GitHubClientError,
    GitHubNotFoundError,
    GitHubRateLimitError,
    PagedResult,
)
from app.services.repo_url import RepoRef

REPO_REF = RepoRef(owner="psf", repo="requests", url="https://github.com/psf/requests")
BASE_SOURCE = source_url(REPO_REF)
SECRET = "ghp_fork_secret_do_not_leak"
RAW_BODY_TEXT = "raw github error body secret"


def paged(items, *, pages_fetched=1, truncated=False):
    return PagedResult(items=items, pages_fetched=pages_fetched, truncated=truncated, headers={})


class FakeClient:
    """Queues results for get_all() calls."""

    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    def get_all(self, path, params=None, max_pages=MAX_PAGES):
        self.calls.append(("get_all", path, params, max_pages))
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def full_fork(**overrides):
    item = {
        "name": "requests",
        "full_name": "alice/requests",
        "html_url": "https://github.com/alice/requests",
        "url": "https://api.github.com/repos/alice/requests",
        "owner": {"login": "alice"},
        "created_at": "2024-02-01T00:00:00Z",
        "pushed_at": "2024-03-01T00:00:00Z",
        "archived": False,
        "stargazers_count": 7,
        "forks_count": 2,
    }
    item.update(overrides)
    return item


def make_evidence(client):
    return collect_fork_evidence(REPO_REF, client=client)


def test_collect_fork_evidence_success_normalizes_only_observable_fields():
    client = FakeClient(paged([full_fork()]))

    evidence = make_evidence(client)

    assert client.calls == [
        (
            "get_all",
            "/repos/psf/requests/forks",
            {"per_page": PER_PAGE, "sort": "newest"},
            MAX_PAGES,
        )
    ]
    forks = evidence["forks"]
    assert forks["status"] == "ok"
    assert forks["source_api_url"] == f"{BASE_SOURCE}/forks?per_page={PER_PAGE}&sort=newest"
    assert forks["collected_at"]
    assert forks["pages_fetched"] == 1
    assert forks["truncated"] is False
    assert forks["items"] == [
        {
            "owner": "alice",
            "repo": "requests",
            "full_name": "alice/requests",
            "url": "https://github.com/alice/requests",
            "source_api_url": "https://api.github.com/repos/alice/requests",
            "created_at": "2024-02-01T00:00:00Z",
            "pushed_at": "2024-03-01T00:00:00Z",
            "archived": False,
            "stars": 7,
            "forks": 2,
        }
    ]
    assert evidence["sources"] == [forks["source_api_url"]]
    assert evidence["unavailable_sections"] == []
    assert evidence["partial"] is False
    for forbidden in ("findings", "score", "ranking", "recommendation", "successor"):
        assert forbidden not in json.dumps(evidence)


def test_collect_fork_evidence_empty_list_is_ok_not_partial():
    client = FakeClient(paged([], pages_fetched=1, truncated=False))

    evidence = make_evidence(client)

    forks = evidence["forks"]
    assert forks["status"] == "ok"
    assert forks["items"] == []
    assert forks["truncated"] is False
    assert evidence["partial"] is False
    assert evidence["unavailable_sections"] == []


def test_collect_fork_evidence_preserves_truncation_and_page_count():
    client = FakeClient(paged([full_fork()], pages_fetched=MAX_PAGES, truncated=True))

    evidence = make_evidence(client)

    forks = evidence["forks"]
    assert forks["status"] == "ok"
    assert forks["pages_fetched"] == MAX_PAGES
    assert forks["truncated"] is True
    assert len(forks["items"]) == 1
    assert evidence["partial"] is False


def test_collect_fork_evidence_tolerates_missing_and_malformed_fields():
    client = FakeClient(
        paged(
            [
                {
                    "name": None,
                    "owner": "not-a-dict",
                    "html_url": None,
                    "url": "https://api.github.com/repos/mystery/repo",
                    "stargazers_count": "many",
                    "forks_count": -1,
                    "archived": "nope",
                },
                {
                    "owner": {"login": "bools"},
                    "name": "repo",
                    "full_name": "bools/repo",
                    "html_url": "https://github.com/bools/repo",
                    "url": "https://api.github.com/repos/bools/repo",
                    "created_at": "2024-01-01T00:00:00Z",
                    "pushed_at": "2024-01-02T00:00:00Z",
                    "archived": True,
                    "stargazers_count": True,
                    "forks_count": False,
                },
            ]
        )
    )

    evidence = make_evidence(client)

    assert evidence["forks"]["status"] == "ok"
    assert evidence["forks"]["items"] == [
        {
            "owner": None,
            "repo": None,
            "full_name": None,
            "url": None,
            "source_api_url": "https://api.github.com/repos/mystery/repo",
            "created_at": None,
            "pushed_at": None,
            "archived": None,
            "stars": None,
            "forks": None,
        },
        {
            "owner": "bools",
            "repo": "repo",
            "full_name": "bools/repo",
            "url": "https://github.com/bools/repo",
            "source_api_url": "https://api.github.com/repos/bools/repo",
            "created_at": "2024-01-01T00:00:00Z",
            "pushed_at": "2024-01-02T00:00:00Z",
            "archived": True,
            "stars": None,
            "forks": None,
        },
    ]


def test_collect_fork_evidence_non_dict_item_marks_unavailable_unexpected_response():
    client = FakeClient(paged([full_fork(), "not-a-dict"], pages_fetched=2, truncated=True))

    evidence = make_evidence(client)

    forks = evidence["forks"]
    assert forks["status"] == "unavailable"
    assert forks["reason"] == "unexpected_response"
    assert forks["items"] == []
    assert forks["pages_fetched"] == 2
    assert forks["truncated"] is True
    assert evidence["unavailable_sections"] == ["forks"]
    assert evidence["partial"] is True


@pytest.mark.parametrize(
    "error, expected_reason, expected_partial",
    [
        (GitHubNotFoundError("missing"), "not_found", False),
        (GitHubClientError("conflict", status_code=409, code="github_error"), "github_conflict", False),
        (GitHubClientError("unexpected 202", status_code=202, code="unexpected_response"), "unexpected_response", True),
        (GitHubClientError("bad shape", status_code=200, code="unexpected_response"), "unexpected_response", True),
        (GitHubClientError("bad json", status_code=200, code="invalid_response"), "invalid_response", True),
        (GitHubClientError("timeout", code="timeout"), "github_timeout", True),
        (GitHubClientError("server", code="github_error"), "github_unavailable", True),
    ],
)
def test_collect_fork_evidence_non_fatal_errors_become_unavailable(error, expected_reason, expected_partial):
    client = FakeClient(error)

    evidence = make_evidence(client)

    forks = evidence["forks"]
    assert forks["status"] == "unavailable"
    assert forks["reason"] == expected_reason
    assert forks["items"] == []
    assert forks["pages_fetched"] == 0
    assert forks["truncated"] is False
    assert evidence["partial"] is expected_partial
    assert evidence["unavailable_sections"] == ([] if not expected_partial else ["forks"])


@pytest.mark.parametrize(
    "error",
    [
        GitHubRateLimitError("limit", status_code=403),
        GitHubClientError("auth", code="auth_error", status_code=401),
        GitHubClientError("unsafe", code="unsafe_redirect"),
        GitHubClientError("unsafe", code="unsafe_url"),
    ],
)
def test_collect_fork_evidence_fatal_errors_propagate(error):
    client = FakeClient(error)

    with pytest.raises(GitHubClientError) as exc_info:
        make_evidence(client)

    assert exc_info.value is error


def test_collect_fork_evidence_does_not_leak_error_text():
    error = GitHubClientError(SECRET, code="network_error", details={"message": RAW_BODY_TEXT})
    client = FakeClient(error)

    evidence = make_evidence(client)

    text = json.dumps(evidence)
    assert SECRET not in text
    assert RAW_BODY_TEXT not in text
    assert evidence["forks"]["reason"] == "github_unavailable"
