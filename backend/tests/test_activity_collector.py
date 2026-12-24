"""Unit tests for bounded activity evidence collection (mocked GitHub client)."""

import json

import pytest

from app.services.activity_collector import (
    MAX_PAGES,
    PER_PAGE,
    RATE_LIMIT_SOURCE,
    collect_activity_evidence,
)
from app.services.collector import source_url
from app.services.github_client import (
    GitHubClient,
    GitHubClientError,
    GitHubNotFoundError,
    GitHubRateLimitError,
    GitHubResponse,
    PagedResult,
)
from app.services.repo_url import RepoRef

REPO_REF = RepoRef(owner="psf", repo="requests", url="https://github.com/psf/requests")
BASE_SOURCE = source_url(REPO_REF)
SECRET = "ghp_activity_secret_do_not_leak"
RAW_BODY_TEXT = "raw github error body secret"


def ok_snapshot(*, limit=5000, remaining=4990, reset=1700000000):
    return GitHubResponse(
        data={"resources": {"core": {"limit": limit, "remaining": remaining, "reset": reset}}},
        headers={},
        url=RATE_LIMIT_SOURCE,
        status_code=200,
    )


def paged(items, *, pages_fetched=1, truncated=False):
    return PagedResult(items=items, pages_fetched=pages_fetched, truncated=truncated, headers={})


class FakeClient:
    """Queues results for /rate_limit get() and the six get_all() sections."""

    def __init__(self, *, snapshot=None, sections=None):
        self.snapshot_results = [snapshot if snapshot is not None else ok_snapshot()]
        self.section_results = list(sections or [paged([]) for _ in range(6)])
        self.calls = []

    def get(self, path, params=None):
        self.calls.append(("get", path, params))
        result = self.snapshot_results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def get_all(self, path, params=None, max_pages=MAX_PAGES):
        self.calls.append(("get_all", path, params, max_pages))
        result = self.section_results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def full_sections():
    return [
        paged([
            {
                "sha": "abc123",
                "message": "Fix bug",
                "commit": {
                    "message": "Fix bug",
                    "author": {"name": "Ada", "email": "ada@example.com", "date": "2024-01-01T00:00:00Z"},
                    "committer": {"date": "2024-01-01T00:01:00Z"},
                },
                "author": {"login": "ada"},
                "html_url": "https://github.com/psf/requests/commit/abc123",
            }
        ]),
        paged([
            {
                "number": 1, "title": "Open issue", "state": "open",
                "created_at": "2024-01-01T00:00:00Z", "updated_at": "2024-01-02T00:00:00Z",
                "closed_at": None, "user": {"login": "reporter"},
                "html_url": "https://github.com/psf/requests/issues/1", "comments": 2,
            },
            {
                "number": 2, "title": "Closed issue", "state": "closed",
                "created_at": "2023-01-01T00:00:00Z", "updated_at": "2023-01-02T00:00:00Z",
                "closed_at": "2023-01-02T00:00:00Z", "user": None,
                "html_url": "https://github.com/psf/requests/issues/2", "comments": 0,
            },
            {
                "number": 3, "title": "PR appearing in issues", "state": "open",
                "pull_request": {"url": "https://api.github.com/repos/psf/requests/pulls/3"},
            },
        ]),
        paged([
            {
                "number": 3, "title": "Open PR", "state": "open", "draft": False,
                "created_at": "2024-02-01T00:00:00Z", "updated_at": "2024-02-02T00:00:00Z",
                "closed_at": None, "merged_at": None, "user": {"login": "dev"},
                "html_url": "https://github.com/psf/requests/pull/3",
            },
            {
                "number": 4, "title": "Merged PR", "state": "closed", "draft": False,
                "created_at": "2023-02-01T00:00:00Z", "updated_at": "2023-02-03T00:00:00Z",
                "closed_at": "2023-02-03T00:00:00Z", "merged_at": "2023-02-03T00:00:00Z",
                "user": None, "html_url": "https://github.com/psf/requests/pull/4",
            },
        ]),
        paged([{"login": "ada", "id": 1, "contributions": 42, "html_url": "https://github.com/ada", "type": "User"}]),
        paged([{
            "tag_name": "v1.0.0", "name": "Version 1", "draft": False, "prerelease": False,
            "created_at": "2024-01-01T00:00:00Z", "published_at": "2024-01-01T00:00:00Z",
            "html_url": "https://github.com/psf/requests/releases/tag/v1.0.0",
            "author": {"login": "ada"},
        }]),
        paged([{"name": "v1.0.0", "commit": {"sha": "abc123"}, "tarball_url": "https://api.github.com/tarball/v1.0.0"}]),
    ]


def make_evidence(client, **kwargs):
    return collect_activity_evidence(REPO_REF, client=client, **kwargs)


# --- Success and field mapping ---


def test_collect_activity_evidence_returns_all_sections_with_sources_and_timestamps():
    client = FakeClient(sections=full_sections())
    evidence = make_evidence(client, default_branch="main")

    assert [call[1] for call in client.calls] == [
        "/rate_limit",
        "/repos/psf/requests/commits",
        "/repos/psf/requests/issues",
        "/repos/psf/requests/pulls",
        "/repos/psf/requests/contributors",
        "/repos/psf/requests/releases",
        "/repos/psf/requests/tags",
    ]
    assert all(call[3] == MAX_PAGES for call in client.calls[1:])
    assert client.calls[1][2] == {"per_page": PER_PAGE, "sha": "main"}
    assert client.calls[2][2]["state"] == "all"

    activity = evidence["activity"]
    assert set(activity) == {
        "rate_limit_snapshot", "commits", "issues", "pull_requests",
        "contributors", "releases", "tags",
    }
    assert activity["rate_limit_snapshot"]["core"] == {"limit": 5000, "remaining": 4990, "reset": 1700000000}
    for name, section in activity.items():
        assert section["status"] == "ok"
        assert section["source_api_url"].startswith("https://api.github.com")
        assert section["collected_at"]

    commit = activity["commits"]["items"][0]
    assert commit["sha"] == "abc123"
    assert commit["authored_at"] == "2024-01-01T00:00:00Z"
    assert commit["committed_at"] == "2024-01-01T00:01:00Z"
    assert commit["author_login"] == "ada"
    assert commit["author_name"] == "Ada"
    assert "email" not in json.dumps(commit)

    issues = activity["issues"]
    assert len(issues["open"]) == 1
    assert len(issues["closed"]) == 1
    assert issues["counts"] == {"open": 1, "closed": 1}
    assert issues["open"][0]["author_login"] == "reporter"
    assert issues["closed"][0]["author_login"] is None

    pulls = activity["pull_requests"]
    assert pulls["counts"] == {"open": 1, "closed": 1}
    assert pulls["open"][0]["merged_at"] is None
    assert pulls["closed"][0]["merged_at"] == "2023-02-03T00:00:00Z"

    assert activity["contributors"]["items"][0]["contributions"] == 42
    assert activity["releases"]["items"][0]["tag_name"] == "v1.0.0"
    assert activity["tags"]["items"][0]["commit_sha"] == "abc123"

    assert evidence["sources"] == [section["source_api_url"] for section in activity.values()]
    assert evidence["partial"] is False
    assert evidence["unavailable_sections"] == []
    for forbidden in ("findings", "score", "roadmap", "abandonment", "recommendations"):
        assert forbidden not in json.dumps(evidence)


def test_commits_omits_sha_when_default_branch_is_unknown():
    client = FakeClient()
    make_evidence(client, default_branch=None)
    assert client.calls[1][2] == {"per_page": PER_PAGE}


def test_empty_lists_are_ok_not_unavailable():
    client = FakeClient()
    evidence = make_evidence(client)
    assert all(section["status"] == "ok" for section in evidence["activity"].values())
    assert evidence["partial"] is False
    assert evidence["activity"]["issues"]["counts"] == {"open": 0, "closed": 0}


def test_bounded_pagination_and_truncation_flags():
    sections = [paged([], pages_fetched=MAX_PAGES, truncated=True) for _ in range(6)]
    client = FakeClient(sections=sections)
    evidence = make_evidence(client)

    assert all(call[3] == MAX_PAGES for call in client.calls[1:])
    assert all(
        section["pages_fetched"] == MAX_PAGES and section["truncated"] is True
        for name, section in evidence["activity"].items()
        if name != "rate_limit_snapshot"
    )


def test_non_dict_item_marks_section_unexpected_response():
    sections = [paged([]) for _ in range(6)]
    sections[0] = paged(["not-a-dict"], pages_fetched=1, truncated=False)
    client = FakeClient(sections=sections)
    evidence = make_evidence(client)

    assert evidence["activity"]["commits"]["status"] == "unavailable"
    assert evidence["activity"]["commits"]["reason"] == "unexpected_response"
    assert evidence["activity"]["commits"]["items"] == []
    assert "activity.commits" in evidence["unavailable_sections"]
    assert evidence["partial"] is True


# --- HTTP 202, 409, 404 classification ---


def test_contributors_empty_202_is_classified_as_computing():
    sections = [paged([]) for _ in range(6)]
    sections[3] = GitHubClientError(
        "Expected a list response from a paginated GitHub endpoint.",
        status_code=202,
        code="unexpected_response",
    )
    client = FakeClient(sections=sections)
    evidence = make_evidence(client)

    assert evidence["activity"]["contributors"]["status"] == "unavailable"
    assert evidence["activity"]["contributors"]["reason"] == "computing"
    assert "activity.contributors" in evidence["unavailable_sections"]
    assert evidence["partial"] is True


def test_contributors_malformed_202_is_not_classified_as_computing():
    sections = [paged([]) for _ in range(6)]
    sections[3] = GitHubClientError(
        "GitHub returned a malformed response.",
        status_code=202,
        code="invalid_response",
    )
    client = FakeClient(sections=sections)
    evidence = make_evidence(client)

    assert evidence["activity"]["contributors"]["reason"] == "invalid_response"


def test_real_client_empty_202_and_malformed_202_are_distinguished():
    """Exercise actual GitHubClient.get_all -> collect_activity_evidence path."""
    class FakeResponse:
        headers = {}

        def __init__(self, raw, status=200):
            self._raw = raw
            self.status = status

        def read(self):
            return self._raw

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    contributor_bodies = iter([b"", b"{broken json"])  # empty 202, then malformed 202

    def fake_urlopen(req, timeout=None):
        if "/rate_limit" in req.full_url:
            body = json.dumps({"resources": {"core": {"limit": 5000, "remaining": 10, "reset": 1}}}).encode()
            return FakeResponse(body)
        if "/contributors" in req.full_url:
            return FakeResponse(next(contributor_bodies), status=202)
        return FakeResponse(b"[]")

    real_client = GitHubClient(token="", urlopen=fake_urlopen)
    # First run: empty 202 -> computing.
    evidence = make_evidence(real_client)
    assert evidence["activity"]["contributors"]["reason"] == "computing"
    # Second run: malformed 202 -> invalid_response, not computing.
    evidence = make_evidence(real_client)
    assert evidence["activity"]["contributors"]["reason"] == "invalid_response"


def test_200_non_list_raises_unexpected_response_reason():
    sections = [paged([]) for _ in range(6)]
    sections[0] = GitHubClientError(
        "Expected a list response from a paginated GitHub endpoint.",
        status_code=200,
        code="unexpected_response",
    )
    client = FakeClient(sections=sections)
    evidence = make_evidence(client)

    assert evidence["activity"]["commits"]["reason"] == "unexpected_response"
    assert "activity.commits" in evidence["unavailable_sections"]


def test_http_409_is_github_conflict_and_not_partial():
    sections = [paged([]) for _ in range(6)]
    sections[0] = GitHubClientError(SECRET, status_code=409, details={"message": RAW_BODY_TEXT})
    client = FakeClient(sections=sections)
    evidence = make_evidence(client)

    assert evidence["activity"]["commits"]["status"] == "unavailable"
    assert evidence["activity"]["commits"]["reason"] == "github_conflict"
    assert "activity.commits" not in evidence["unavailable_sections"]
    assert evidence["partial"] is False
    assert SECRET not in json.dumps(evidence)
    assert RAW_BODY_TEXT not in json.dumps(evidence)


def test_http_409_with_unexpected_response_code_is_github_conflict():
    sections = [paged([]) for _ in range(6)]
    sections[3] = GitHubClientError(
        "Expected a list response from a paginated GitHub endpoint.",
        status_code=409,
        code="unexpected_response",
        details={"message": RAW_BODY_TEXT},
    )
    client = FakeClient(sections=sections)
    evidence = make_evidence(client)

    assert evidence["activity"]["contributors"]["reason"] == "github_conflict"
    assert "activity.contributors" not in evidence["unavailable_sections"]
    assert evidence["partial"] is False
    assert RAW_BODY_TEXT not in json.dumps(evidence)


def test_404_is_not_found_and_not_partial():
    sections = [paged([]) for _ in range(6)]
    sections[5] = GitHubNotFoundError(SECRET, status_code=404)
    client = FakeClient(sections=sections)
    evidence = make_evidence(client)

    assert evidence["activity"]["tags"]["reason"] == "not_found"
    assert evidence["partial"] is False


# --- Rate limits and fatal errors ---


def test_zero_remaining_rate_limit_stops_before_activity_requests():
    client = FakeClient(snapshot=ok_snapshot(remaining=0, reset=1700000123))
    with pytest.raises(GitHubRateLimitError) as exc_info:
        make_evidence(client)

    assert exc_info.value.reset_at == 1700000123
    assert len(client.calls) == 1  # only /rate_limit


def test_rate_limit_snapshot_failure_is_non_fatal():
    client = FakeClient(
        snapshot=GitHubClientError(SECRET, code="network_error", details={"message": RAW_BODY_TEXT}),
    )
    evidence = make_evidence(client)

    assert evidence["activity"]["rate_limit_snapshot"]["status"] == "unavailable"
    assert evidence["activity"]["rate_limit_snapshot"]["reason"] == "github_unavailable"
    assert "activity.rate_limit_snapshot" in evidence["unavailable_sections"]
    assert len(client.calls) == 7
    assert SECRET not in json.dumps(evidence)
    assert RAW_BODY_TEXT not in json.dumps(evidence)


def test_rate_limit_snapshot_ignores_non_integer_fields():
    response = GitHubResponse(
        data={"resources": {"core": {"limit": 5000, "remaining": 10, "reset": "soon", "extra": SECRET}}},
        headers={},
        url=RATE_LIMIT_SOURCE,
        status_code=200,
    )
    client = FakeClient(snapshot=response)
    evidence = make_evidence(client)

    assert evidence["activity"]["rate_limit_snapshot"]["core"] == {"limit": 5000, "remaining": 10}
    assert "extra" not in json.dumps(evidence)


@pytest.mark.parametrize(
    "error",
    [
        GitHubRateLimitError(SECRET, status_code=429, details={"message": RAW_BODY_TEXT}),
        GitHubClientError(SECRET, code="auth_error", details={"message": RAW_BODY_TEXT}),
        GitHubClientError(SECRET, code="unsafe_url", details={"message": RAW_BODY_TEXT}),
        GitHubClientError(SECRET, code="unsafe_redirect", details={"message": RAW_BODY_TEXT}),
    ],
)
def test_fatal_github_errors_propagate_and_stop_collection(error):
    sections = [paged([]) for _ in range(6)]
    sections[1] = error
    client = FakeClient(sections=sections)

    with pytest.raises(GitHubClientError) as exc_info:
        make_evidence(client)

    assert exc_info.value is error
    assert len(client.calls) == 3  # /rate_limit, commits, issues


def test_non_fatal_error_text_never_appears_in_evidence():
    sections = [paged([]) for _ in range(6)]
    sections[2] = GitHubClientError(SECRET, code="network_error", details={"message": RAW_BODY_TEXT})
    client = FakeClient(sections=sections)
    evidence = make_evidence(client)

    assert evidence["activity"]["pull_requests"]["reason"] == "github_unavailable"
    assert "activity.pull_requests" in evidence["unavailable_sections"]
    payload = json.dumps(evidence)
    assert SECRET not in payload
    assert RAW_BODY_TEXT not in payload
