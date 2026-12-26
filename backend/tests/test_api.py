import copy
import importlib

import pytest

from app import create_app
from app import config as config_module
from app.api import investigations as investigations_api
from app.services.github_client import (
    GitHubClientError,
    GitHubNotFoundError,
    GitHubRateLimitError,
    GitHubServerError,
    GitHubTimeoutError,
)

SECRET = "ghp_secret_do_not_leak"
RAW_BODY_TEXT = "raw response body secret"


def make_client():
    app = create_app()
    app.config.update(TESTING=True)
    return app.test_client()


def test_debug_disabled_by_default(monkeypatch):
    original_debug = config_module.Config.DEBUG
    monkeypatch.delenv("FLASK_DEBUG", raising=False)
    loaded = importlib.reload(config_module)
    try:
        assert loaded.Config.DEBUG is False
    finally:
        # Restore the original env-dependent value after removing FLASK_DEBUG.
        monkeypatch.setenv("FLASK_DEBUG", "1" if original_debug else "0")
        importlib.reload(config_module)


def test_health_endpoint():
    client = make_client()
    res = client.get("/api/health")
    assert res.status_code == 200
    body = res.get_json()
    assert body["status"] == "ok"
    assert body["service"] == "digital-archaeologist-api"


def test_validate_endpoint_accepts_repo_url():
    client = make_client()
    res = client.post(
        "/api/investigations/validate",
        json={"url": "https://github.com/psf/requests"},
    )
    assert res.status_code == 200
    body = res.get_json()
    assert body["valid"] is True
    assert body["owner"] == "psf"
    assert body["repo"] == "requests"
    assert body["normalized_url"] == "https://github.com/psf/requests"
    assert body["next_phase"] == "Choose Investigate repository to collect bounded public GitHub evidence and view the qualitative assessment."


def test_validate_endpoint_rejects_bad_url():
    client = make_client()
    res = client.post("/api/investigations/validate", json={"url": "not-a-url"})
    assert res.status_code == 400
    body = res.get_json()
    assert body["error"]["code"] == "invalid_repo_url"


def test_validate_endpoint_rejects_non_json():
    client = make_client()
    res = client.post("/api/investigations/validate", data="oops")
    assert res.status_code == 400
    body = res.get_json()
    assert body["error"]["code"] == "invalid_json"


# --- POST /api/investigations ---


def _fork_sample():
    return {
        "forks": {
            "source_api_url": "https://api.github.com/repos/psf/requests/forks?per_page=30&sort=newest",
            "collected_at": "2024-05-01T00:00:00+00:00",
            "status": "ok",
            "pages_fetched": 1,
            "truncated": False,
            "items": [],
        },
        "sources": ["https://api.github.com/repos/psf/requests/forks?per_page=30&sort=newest"],
        "unavailable_sections": [],
        "partial": False,
    }


def test_create_investigation_returns_raw_evidence(monkeypatch):
    sample = {
        "repository": {"owner": "psf", "repo": "requests", "url": "https://github.com/psf/requests"},
        "readme": {"present": True, "content": "# Requests"},
        "languages": {"available": True, "bytes_by_language": {"Python": 100}},
        "sources": ["https://api.github.com/repos/psf/requests"],
        "partial": False,
        "unavailable_sections": [],
        "note": "Raw observable GitHub data only.",
        "activity": {},
    }

    def fake_collect(repo_ref, *, client):
        assert repo_ref.owner == "psf"
        assert repo_ref.repo == "requests"
        return sample

    def fake_activity(_repo_ref, *, client, default_branch=None):
        return {"activity": {}, "sources": [], "unavailable_sections": [], "partial": False}

    def fake_forks(_repo_ref, *, client):
        return _fork_sample()

    monkeypatch.setattr(investigations_api, "collect_core_evidence", fake_collect)
    monkeypatch.setattr(investigations_api, "collect_activity_evidence", fake_activity)
    monkeypatch.setattr(investigations_api, "collect_fork_evidence", fake_forks)
    res = make_client().post(
        "/api/investigations",
        json={"url": "https://github.com/psf/requests"},
    )
    assert res.status_code == 200
    body = res.get_json()
    assessment = body.pop("assessment")
    expected = dict(sample)
    expected["forks"] = _fork_sample()["forks"]
    expected["sources"] = sample["sources"] + _fork_sample()["sources"]
    assert body == expected
    assert set(assessment) == {"collected_at", "facts", "indicators", "assumptions", "limitations", "summary"}
    for forbidden_key in ("findings", "roadmap", "score", "health_score"):
        assert forbidden_key not in body


def test_create_investigation_rejects_invalid_json():
    res = make_client().post("/api/investigations", data="oops")
    assert res.status_code == 400
    assert res.get_json()["error"]["code"] == "invalid_json"


def test_create_investigation_rejects_bad_url():
    res = make_client().post("/api/investigations", json={"url": "https://gitlab.com/psf/requests"})
    assert res.status_code == 400
    assert res.get_json()["error"]["code"] == "invalid_repo_url"


@pytest.mark.parametrize(
    "error, expected_status, expected_code",
    [
        (GitHubNotFoundError(SECRET, details={"message": RAW_BODY_TEXT}), 404, "repository_not_found"),
        (
            GitHubRateLimitError(SECRET, status_code=429, reset_at=1700000000, details={"message": RAW_BODY_TEXT}),
            429,
            "github_rate_limit",
        ),
        (GitHubClientError(SECRET, code="auth_error", details={"message": RAW_BODY_TEXT}), 502, "github_auth_error"),
        (GitHubClientError(SECRET, code="forbidden", details={"message": RAW_BODY_TEXT}), 403, "github_forbidden"),
        (GitHubClientError(SECRET, code="unsafe_redirect", details={"message": RAW_BODY_TEXT}), 502, "github_unsafe_response"),
        (GitHubClientError(SECRET, code="unsafe_url", details={"message": RAW_BODY_TEXT}), 502, "github_unsafe_response"),
        (GitHubClientError(SECRET, code="invalid_response", details={"message": RAW_BODY_TEXT}), 502, "github_invalid_response"),
        (GitHubClientError(SECRET, code="unexpected_response", details={"message": RAW_BODY_TEXT}), 502, "github_invalid_response"),
        (GitHubTimeoutError(SECRET, details={"message": RAW_BODY_TEXT}), 504, "github_timeout"),
        (GitHubServerError(SECRET, status_code=503, details={"message": RAW_BODY_TEXT}), 502, "github_unavailable"),
        (GitHubClientError(SECRET, code="network_error", details={"message": RAW_BODY_TEXT}), 502, "github_unavailable"),
        (GitHubClientError(SECRET, details={"message": RAW_BODY_TEXT}), 502, "github_unavailable"),
    ],
)
def test_create_investigation_sanitizes_github_errors(monkeypatch, error, expected_status, expected_code):
    def fake_collect(_repo_ref, *, client):
        raise error

    monkeypatch.setattr(investigations_api, "collect_core_evidence", fake_collect)
    res = make_client().post(
        "/api/investigations",
        json={"url": "https://github.com/psf/requests"},
    )
    assert res.status_code == expected_status
    body = res.get_json()
    assert body["error"]["code"] == expected_code
    assert body["error"]["message"]
    text = res.get_data(as_text=True)
    assert SECRET not in text
    assert RAW_BODY_TEXT not in text
    assert "Bearer" not in text
    assert "Authorization" not in text

    if expected_code == "github_rate_limit":
        assert body["error"]["details"] == {"reset_at": 1700000000}


def test_rate_limit_error_includes_only_numeric_retry_after(monkeypatch):
    error = GitHubRateLimitError(
        SECRET,
        status_code=429,
        retry_after=30,
        details={"message": RAW_BODY_TEXT},
    )
    def fake_collect(_repo_ref, *, client):
        raise error

    monkeypatch.setattr(investigations_api, "collect_core_evidence", fake_collect)
    res = make_client().post("/api/investigations", json={"url": "https://github.com/psf/requests"})

    assert res.status_code == 429
    assert res.get_json()["error"]["details"] == {"retry_after": 30}
    assert SECRET not in res.get_data(as_text=True)
    assert RAW_BODY_TEXT not in res.get_data(as_text=True)


# --- Milestone 3: activity wiring ---


def _core_sample():
    return {
        "repository": {"owner": "psf", "repo": "requests", "default_branch": "main"},
        "readme": {"present": False},
        "languages": {"available": True},
        "sources": ["https://api.github.com/repos/psf/requests"],
        "partial": False,
        "unavailable_sections": [],
        "note": "Raw observable GitHub data only. No analysis is embedded in these raw fields; the additive assessment interprets this evidence separately with facts, indicators, assumptions, and limitations.",
    }


def test_create_investigation_merges_activity_and_forks_and_shares_one_client(monkeypatch):
    shared_client = object()
    activity_sample = {
        "activity": {"commits": {"status": "ok", "items": []}},
        "sources": ["https://api.github.com/repos/psf/requests/commits?per_page=30"],
        "unavailable_sections": ["activity.contributors"],
        "partial": True,
    }
    forks_sample = {
        "forks": {
            "source_api_url": "https://api.github.com/repos/psf/requests/forks?per_page=30&sort=newest",
            "collected_at": "2024-05-01T00:00:00+00:00",
            "status": "ok",
            "pages_fetched": 1,
            "truncated": False,
            "items": [],
        },
        "sources": ["https://api.github.com/repos/psf/requests/forks?per_page=30&sort=newest"],
        "unavailable_sections": [],
        "partial": False,
    }

    def fake_github_client():
        return shared_client

    def fake_core(_repo_ref, *, client):
        assert client is shared_client
        return _core_sample()

    def fake_activity(_repo_ref, *, client, default_branch=None):
        assert client is shared_client
        assert default_branch == "main"
        return activity_sample

    def fake_forks(_repo_ref, *, client):
        assert client is shared_client
        return forks_sample

    monkeypatch.setattr(investigations_api, "GitHubClient", fake_github_client)
    monkeypatch.setattr(investigations_api, "collect_core_evidence", fake_core)
    monkeypatch.setattr(investigations_api, "collect_activity_evidence", fake_activity)
    monkeypatch.setattr(investigations_api, "collect_fork_evidence", fake_forks)

    res = make_client().post("/api/investigations", json={"url": "https://github.com/psf/requests"})
    assert res.status_code == 200
    body = res.get_json()
    assert body["activity"] == activity_sample["activity"]
    assert body["forks"] == forks_sample["forks"]
    assert body["sources"] == [
        "https://api.github.com/repos/psf/requests",
        "https://api.github.com/repos/psf/requests/commits?per_page=30",
        "https://api.github.com/repos/psf/requests/forks?per_page=30&sort=newest",
    ]
    assert body["unavailable_sections"] == ["activity.contributors"]
    assert body["partial"] is True
    assert body["note"].startswith("Raw observable GitHub data only.")
    assert "additive assessment" in body["note"]
    for forbidden_key in ("findings", "roadmap", "score", "abandonment"):
        assert forbidden_key not in res.get_data(as_text=True)


def test_create_investigation_merges_nonfatal_fork_unavailable_and_keeps_assessment(monkeypatch):
    shared_client = object()
    activity_sample = {
        "activity": {"commits": {"status": "ok", "items": []}},
        "sources": ["https://api.github.com/repos/psf/requests/commits?per_page=30"],
        "unavailable_sections": [],
        "partial": False,
    }
    forks_sample = {
        "forks": {
            "source_api_url": "https://api.github.com/repos/psf/requests/forks?per_page=30&sort=newest",
            "collected_at": "2024-05-01T00:00:00+00:00",
            "status": "unavailable",
            "reason": "unexpected_response",
            "pages_fetched": 0,
            "truncated": False,
            "items": [],
        },
        "sources": ["https://api.github.com/repos/psf/requests/forks?per_page=30&sort=newest"],
        "unavailable_sections": ["forks"],
        "partial": True,
    }

    def fake_github_client():
        return shared_client

    def fake_core(_repo_ref, *, client):
        assert client is shared_client
        return _core_sample()

    def fake_activity(_repo_ref, *, client, default_branch=None):
        assert client is shared_client
        return activity_sample

    def fake_forks(_repo_ref, *, client):
        assert client is shared_client
        return forks_sample

    monkeypatch.setattr(investigations_api, "GitHubClient", fake_github_client)
    monkeypatch.setattr(investigations_api, "collect_core_evidence", fake_core)
    monkeypatch.setattr(investigations_api, "collect_activity_evidence", fake_activity)
    monkeypatch.setattr(investigations_api, "collect_fork_evidence", fake_forks)

    res = make_client().post("/api/investigations", json={"url": "https://github.com/psf/requests"})
    assert res.status_code == 200
    body = res.get_json()

    assert body["forks"] == forks_sample["forks"]
    assert body["sources"] == [
        "https://api.github.com/repos/psf/requests",
        "https://api.github.com/repos/psf/requests/commits?per_page=30",
        "https://api.github.com/repos/psf/requests/forks?per_page=30&sort=newest",
    ]
    assert body["unavailable_sections"] == ["forks"]
    assert body["partial"] is True
    assert isinstance(body.get("assessment"), dict)
    limitation_ids = [item["id"] for item in body["assessment"]["limitations"]]
    assert "forks_unavailable" in limitation_ids
    assert "partial_investigation" in limitation_ids


@pytest.mark.parametrize("reason", ["not_found", "github_conflict"])
def test_create_investigation_merges_fork_not_found_or_conflict_as_non_partial(monkeypatch, reason):
    forks_sample = {
        "forks": {
            "source_api_url": "https://api.github.com/repos/psf/requests/forks?per_page=30&sort=newest",
            "collected_at": "2024-05-01T00:00:00+00:00",
            "status": "unavailable",
            "reason": reason,
            "pages_fetched": 0,
            "truncated": False,
            "items": [],
        },
        "sources": ["https://api.github.com/repos/psf/requests/forks?per_page=30&sort=newest"],
        "unavailable_sections": [],
        "partial": False,
    }

    monkeypatch.setattr(investigations_api, "collect_core_evidence", lambda _r, *, client: _core_sample())
    monkeypatch.setattr(
        investigations_api,
        "collect_activity_evidence",
        lambda _r, *, client, default_branch=None: {"activity": {}, "sources": [], "unavailable_sections": [], "partial": False},
    )
    monkeypatch.setattr(investigations_api, "collect_fork_evidence", lambda _r, *, client: forks_sample)

    res = make_client().post("/api/investigations", json={"url": "https://github.com/psf/requests"})
    assert res.status_code == 200
    body = res.get_json()

    assert body["forks"]["reason"] == reason
    assert body["unavailable_sections"] == []
    assert body["partial"] is False
    limitation_ids = [item["id"] for item in body["assessment"]["limitations"]]
    assert "forks_unavailable" in limitation_ids
    assert "partial_investigation" not in limitation_ids


@pytest.mark.parametrize(
    "error, expected_status, expected_code",
    [
        (
            GitHubRateLimitError(SECRET, status_code=403, reset_at=1700000000, details={"message": RAW_BODY_TEXT}),
            429,
            "github_rate_limit",
        ),
        (
            GitHubClientError(SECRET, code="unsafe_redirect", details={"message": RAW_BODY_TEXT}),
            502,
            "github_unsafe_response",
        ),
        (
            GitHubClientError(SECRET, code="auth_error", details={"message": RAW_BODY_TEXT}),
            502,
            "github_auth_error",
        ),
        (
            GitHubTimeoutError(SECRET, details={"message": RAW_BODY_TEXT}),
            504,
            "github_timeout",
        ),
    ],
)
def test_create_investigation_sanitizes_fork_fatal_errors(monkeypatch, error, expected_status, expected_code):
    def fake_core(_repo_ref, *, client):
        return _core_sample()

    def fake_activity(_repo_ref, *, client, default_branch=None):
        return {"activity": {}, "sources": [], "unavailable_sections": [], "partial": False}

    def fake_forks(_repo_ref, *, client):
        raise error

    monkeypatch.setattr(investigations_api, "collect_core_evidence", fake_core)
    monkeypatch.setattr(investigations_api, "collect_activity_evidence", fake_activity)
    monkeypatch.setattr(investigations_api, "collect_fork_evidence", fake_forks)
    res = make_client().post("/api/investigations", json={"url": "https://github.com/psf/requests"})

    assert res.status_code == expected_status
    assert res.get_json()["error"]["code"] == expected_code
    assert "assessment" not in res.get_json()
    text = res.get_data(as_text=True)
    assert SECRET not in text
    assert RAW_BODY_TEXT not in text


@pytest.mark.parametrize(
    "error, expected_status, expected_code",
    [
        (
            GitHubRateLimitError(SECRET, status_code=403, reset_at=1700000000, details={"message": RAW_BODY_TEXT}),
            429,
            "github_rate_limit",
        ),
        (
            GitHubClientError(SECRET, code="unsafe_redirect", details={"message": RAW_BODY_TEXT}),
            502,
            "github_unsafe_response",
        ),
        (
            GitHubTimeoutError(SECRET, details={"message": RAW_BODY_TEXT}),
            504,
            "github_timeout",
        ),
    ],
)
def test_create_investigation_sanitizes_activity_fatal_errors(monkeypatch, error, expected_status, expected_code):
    def fake_core(_repo_ref, *, client):
        return _core_sample()

    def fake_activity(_repo_ref, *, client, default_branch=None):
        raise error

    monkeypatch.setattr(investigations_api, "collect_core_evidence", fake_core)
    monkeypatch.setattr(investigations_api, "collect_activity_evidence", fake_activity)
    res = make_client().post("/api/investigations", json={"url": "https://github.com/psf/requests"})

    assert res.status_code == expected_status
    assert res.get_json()["error"]["code"] == expected_code
    assert "assessment" not in res.get_json()
    text = res.get_data(as_text=True)
    assert SECRET not in text
    assert RAW_BODY_TEXT not in text


# --- Milestone 4A: additive assessment wiring ---


def test_create_investigation_adds_deterministic_assessment_without_mutating_evidence(monkeypatch):
    sample = {
        "repository": {
            "owner": "psf", "repo": "requests", "default_branch": "main",
            "archived": True, "disabled": False, "pushed_at": "2024-04-01T00:00:00Z",
            "license": {"name": "Apache License 2.0", "spdx_id": "Apache-2.0"},
            "collected_at": "2024-05-01T00:00:00+00:00",
            "source_api_url": "https://api.github.com/repos/psf/requests",
        },
        "readme": {"present": True, "source_api_url": "https://api.github.com/repos/psf/requests/readme"},
        "languages": {"available": True, "source_api_url": "https://api.github.com/repos/psf/requests/languages"},
        "sources": [
            "https://api.github.com/repos/psf/requests",
            "https://api.github.com/repos/psf/requests/readme",
            "https://api.github.com/repos/psf/requests/languages",
        ],
        "partial": False,
        "unavailable_sections": [],
        "note": "Raw observable GitHub data only.",
        "activity": {},
    }
    raw_before = copy.deepcopy(sample)

    def fake_collect(repo_ref, *, client):
        return sample

    def fake_activity(_repo_ref, *, client, default_branch=None):
        return {"activity": {}, "sources": [], "unavailable_sections": [], "partial": False}

    def fake_forks(_repo_ref, *, client):
        return _fork_sample()

    monkeypatch.setattr(investigations_api, "collect_core_evidence", fake_collect)
    monkeypatch.setattr(investigations_api, "collect_activity_evidence", fake_activity)
    monkeypatch.setattr(investigations_api, "collect_fork_evidence", fake_forks)
    res = make_client().post("/api/investigations", json={"url": "https://github.com/psf/requests"})
    assert res.status_code == 200
    body = res.get_json()
    assessment = body["assessment"]

    assert assessment["collected_at"] == "2024-05-01T00:00:00+00:00"
    assert [item["id"] for item in assessment["indicators"]] == [
        "archived_status", "disabled_status", "reported_push_timestamp", "readme_present", "license_metadata",
    ]
    assert assessment["summary"]["indicator_ids"] == [
        item["id"] for item in assessment["indicators"]
    ]
    assert len(assessment["assumptions"]) == 5
    assert sample == raw_before
    assert body["repository"] == raw_before["repository"]
    assert body["readme"] == raw_before["readme"]
    assert body["languages"] == raw_before["languages"]
    assert body["sources"] == raw_before["sources"] + _fork_sample()["sources"]
    assert body["forks"] == _fork_sample()["forks"]
