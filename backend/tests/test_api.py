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


from app.services import user_store as user_store_module  # noqa: E402

TEST_USER = {"id": 7, "username": "test_user", "is_admin": False}
OTHER_USER = {"id": 8, "username": "other_user", "is_admin": False}
CSRF_HEADERS = {"X-CSRF-Token": "test-csrf-token"}
_USERS: dict[int, dict] = {}


@pytest.fixture(autouse=True)
def _stub_user_lookup(monkeypatch):
    """Resolve the session user from an in-memory map; no real MySQL in tests."""
    _USERS.clear()
    monkeypatch.setattr(user_store_module, "get_user_by_id", lambda uid: _USERS.get(int(uid)))


def make_client(*, user=None):
    app = create_app()
    app.config.update(TESTING=True)
    client = app.test_client()
    if user is not None:
        _USERS[int(user["id"])] = user
        with client.session_transaction() as sess:
            sess["user_id"] = int(user["id"])
            sess["username"] = user["username"]
            sess["is_admin"] = bool(user.get("is_admin", False))
            sess["csrf_token"] = "test-csrf-token"
    return client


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


def test_cors_allows_only_configured_origins_and_methods():
    from app import create_app as build_app

    class ProdConfig(config_module.Config):
        CORS_ORIGINS = "https://app.example, https://app.example,https://www.app.example"

    app = build_app(ProdConfig)
    app.config.update(TESTING=True)
    client = app.test_client()

    allowed = client.options(
        "/api/health",
        headers={
            "Origin": "https://app.example",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "Content-Type, X-CSRF-Token",
        },
    )
    assert allowed.status_code == 200
    assert allowed.headers.get("Access-Control-Allow-Origin") == "https://app.example"
    assert allowed.headers.get("Access-Control-Allow-Credentials") == "true"
    assert "X-CSRF-Token" in allowed.headers.get("Access-Control-Allow-Headers", "")
    assert "GET" in allowed.headers.get("Access-Control-Allow-Methods", "")
    assert "POST" in allowed.headers.get("Access-Control-Allow-Methods", "")

    blocked = client.options(
        "/api/health",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert blocked.headers.get("Access-Control-Allow-Origin") is None


def test_cors_rejects_wildcard_and_invalid_origins():
    from app import create_app as build_app

    class WildcardConfig(config_module.Config):
        CORS_ORIGINS = "*"

    with pytest.raises(ValueError, match="CORS_ORIGINS"):
        build_app(WildcardConfig)

    class PathOriginConfig(config_module.Config):
        CORS_ORIGINS = "https://app.example/some/path"

    with pytest.raises(ValueError, match="CORS_ORIGINS"):
        build_app(PathOriginConfig)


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

    def fake_save(repo_ref, report, *, owner_user_id):
        assert repo_ref.owner == "psf"
        assert repo_ref.repo == "requests"
        assert "assessment" in report
        assert "snapshot_id" not in report
        assert "saved" not in report
        return {"snapshot_id": 101, "saved_at": "2024-01-02T03:04:05+00:00"}

    monkeypatch.setattr(investigations_api, "collect_core_evidence", fake_collect)
    monkeypatch.setattr(investigations_api, "collect_activity_evidence", fake_activity)
    monkeypatch.setattr(investigations_api, "collect_fork_evidence", fake_forks)
    monkeypatch.setattr(investigations_api, "save_snapshot", fake_save)
    res = make_client(user=TEST_USER).post(
        "/api/investigations",
        json={"url": "https://github.com/psf/requests"},
        headers=CSRF_HEADERS,
    )
    assert res.status_code == 200
    body = res.get_json()
    assessment = body.pop("assessment")
    expected = dict(sample)
    expected["forks"] = _fork_sample()["forks"]
    expected["sources"] = sample["sources"] + _fork_sample()["sources"]
    expected["saved"] = True
    expected["snapshot_id"] = 101
    expected["saved_at"] = "2024-01-02T03:04:05+00:00"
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
    monkeypatch.setattr(investigations_api, "save_snapshot", lambda _repo_ref, _report, *, owner_user_id: {"snapshot_id": 7, "saved_at": "2024-01-01T00:00:00+00:00"})

    res = make_client(user=TEST_USER).post("/api/investigations", json={"url": "https://github.com/psf/requests"}, headers=CSRF_HEADERS)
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
    assert body["saved"] is True
    assert body["snapshot_id"] == 7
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
    monkeypatch.setattr(investigations_api, "save_snapshot", lambda _repo_ref, _report, *, owner_user_id: {"snapshot_id": 8, "saved_at": "2024-01-01T00:00:00+00:00"})

    res = make_client(user=TEST_USER).post("/api/investigations", json={"url": "https://github.com/psf/requests"}, headers=CSRF_HEADERS)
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
    assert body["saved"] is True
    assert body["snapshot_id"] == 8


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
    monkeypatch.setattr(investigations_api, "save_snapshot", lambda _repo_ref, _report, *, owner_user_id: {"snapshot_id": 9, "saved_at": "2024-01-01T00:00:00+00:00"})

    res = make_client(user=TEST_USER).post("/api/investigations", json={"url": "https://github.com/psf/requests"}, headers=CSRF_HEADERS)
    assert res.status_code == 200
    body = res.get_json()

    assert body["forks"]["reason"] == reason
    assert body["unavailable_sections"] == []
    assert body["partial"] is False
    limitation_ids = [item["id"] for item in body["assessment"]["limitations"]]
    assert "forks_unavailable" in limitation_ids
    assert "partial_investigation" not in limitation_ids
    assert body["saved"] is True
    assert body["snapshot_id"] == 9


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
    monkeypatch.setattr(investigations_api, "save_snapshot", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("save must not run on fatal collector error")))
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
    monkeypatch.setattr(investigations_api, "save_snapshot", lambda _repo_ref, _report, *, owner_user_id: {"snapshot_id": 10, "saved_at": "2024-01-01T00:00:00+00:00"})
    res = make_client(user=TEST_USER).post("/api/investigations", json={"url": "https://github.com/psf/requests"}, headers=CSRF_HEADERS)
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
    assert body["saved"] is True
    assert body["snapshot_id"] == 10



def test_create_investigation_returns_report_when_snapshot_save_fails(monkeypatch):
    sample = {
        "repository": {"owner": "psf", "repo": "requests", "url": "https://github.com/psf/requests"},
        "sources": ["https://api.github.com/repos/psf/requests"],
        "partial": False,
        "unavailable_sections": [],
        "note": "Raw observable GitHub data only.",
        "activity": {},
    }

    monkeypatch.setattr(investigations_api, "collect_core_evidence", lambda *_args, **_kwargs: sample)
    monkeypatch.setattr(investigations_api, "collect_activity_evidence", lambda *_args, **_kwargs: {"activity": {}, "sources": [], "unavailable_sections": [], "partial": False})
    monkeypatch.setattr(investigations_api, "collect_fork_evidence", lambda *_args, **_kwargs: _fork_sample())

    def fake_save(_repo_ref, report, *, owner_user_id):
        assert owner_user_id == TEST_USER["id"]
        assert report["repository"]["owner"] == "psf"
        assert "snapshot_id" not in report
        raise RuntimeError("db password=secret should not leak")

    monkeypatch.setattr(investigations_api, "save_snapshot", fake_save)

    res = make_client(user=TEST_USER).post("/api/investigations", json={"url": "https://github.com/psf/requests"}, headers=CSRF_HEADERS)
    assert res.status_code == 200
    body = res.get_json()
    assert body["repository"]["repo"] == "requests"
    assert body["assessment"]["summary"]
    assert body["saved"] is False
    assert body["snapshot_id"] is None
    assert body["save_warning"] == investigations_api.SAVE_WARNING
    text = res.get_data(as_text=True)
    assert "secret should not leak" not in text
    assert "password" not in text.lower()
    assert "db down" not in text.lower()


def test_create_investigation_does_not_save_for_anonymous_visitor(monkeypatch):
    monkeypatch.setattr(investigations_api, "collect_core_evidence", lambda *_args, **_kwargs: _core_sample())
    monkeypatch.setattr(
        investigations_api,
        "collect_activity_evidence",
        lambda *_args, **_kwargs: {"activity": {}, "sources": [], "unavailable_sections": [], "partial": False},
    )
    monkeypatch.setattr(investigations_api, "collect_fork_evidence", lambda *_args, **_kwargs: _fork_sample())

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("save_snapshot must not be called for anonymous visitors")

    monkeypatch.setattr(investigations_api, "save_snapshot", fail_if_called)

    res = make_client().post("/api/investigations", json={"url": "https://github.com/psf/requests"})

    assert res.status_code == 200
    body = res.get_json()
    assert body["saved"] is False
    assert body["snapshot_id"] is None
    assert body["save_warning"] == investigations_api.SIGN_IN_TO_SAVE_WARNING
    assert body["repository"]["owner"] == "psf"
    assert body["repository"]["repo"] == "requests"
    assert "assessment" in body
    assert body["forks"] == _fork_sample()["forks"]


def test_create_investigation_saves_snapshot_for_signed_in_user(monkeypatch):
    monkeypatch.setattr(investigations_api, "collect_core_evidence", lambda *_args, **_kwargs: _core_sample())
    monkeypatch.setattr(
        investigations_api,
        "collect_activity_evidence",
        lambda *_args, **_kwargs: {"activity": {}, "sources": [], "unavailable_sections": [], "partial": False},
    )
    monkeypatch.setattr(investigations_api, "collect_fork_evidence", lambda *_args, **_kwargs: _fork_sample())
    def fake_save(_ref, _report, *, owner_user_id):
        assert owner_user_id == TEST_USER["id"]
        return {"snapshot_id": 42, "saved_at": "2024-01-02T00:00:00+00:00"}

    monkeypatch.setattr(investigations_api, "save_snapshot", fake_save)

    res = make_client(user=TEST_USER).post("/api/investigations", json={"url": "https://github.com/psf/requests"}, headers=CSRF_HEADERS)

    assert res.status_code == 200
    body = res.get_json()
    assert body["saved"] is True
    assert body["snapshot_id"] == 42
    assert body["saved_at"] == "2024-01-02T00:00:00+00:00"
    assert "save_warning" not in body
    assert body["repository"]["owner"] == "psf"
    assert body["repository"]["repo"] == "requests"


def test_history_endpoints_require_login_and_do_not_query_store(monkeypatch):
    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("history store must not be queried for anonymous visitors")

    monkeypatch.setattr(investigations_api, "list_snapshots", fail_if_called)
    monkeypatch.setattr(investigations_api, "get_snapshot", fail_if_called)
    monkeypatch.setattr(investigations_api, "compare_snapshots", fail_if_called)

    client = make_client()
    for path in [
        "/api/investigations",
        "/api/investigations/7",
        "/api/investigations/compare?left=1&right=2",
    ]:
        res = client.get(path)
        assert res.status_code == 401
        assert res.get_json()["error"]["code"] == "authentication_required"


def test_authenticated_post_requires_csrf_token(monkeypatch):
    monkeypatch.setattr(investigations_api, "collect_core_evidence", lambda *_args, **_kwargs: _core_sample())
    monkeypatch.setattr(
        investigations_api,
        "collect_activity_evidence",
        lambda *_args, **_kwargs: {"activity": {}, "sources": [], "unavailable_sections": [], "partial": False},
    )
    monkeypatch.setattr(investigations_api, "collect_fork_evidence", lambda *_args, **_kwargs: _fork_sample())

    client = make_client(user=TEST_USER)
    res = client.post("/api/investigations", json={"url": "https://github.com/psf/requests"})
    assert res.status_code == 403
    assert res.get_json()["error"]["code"] == "csrf_failed"


def test_user_cannot_read_or_compare_another_users_snapshots(monkeypatch):
    other_snapshot = {"snapshot_id": 9, "repo_owner": "psf", "repo_name": "requests", "report": _core_sample()}
    captured = {}

    def fake_get_snapshot(snapshot_id, *, owner_user_id):
        captured["owner"] = owner_user_id
        return other_snapshot if snapshot_id == 9 and owner_user_id == OTHER_USER["id"] else None

    monkeypatch.setattr(investigations_api, "get_snapshot", fake_get_snapshot)

    client = make_client(user=TEST_USER)
    assert client.get("/api/investigations/9").status_code == 404
    compare = client.get("/api/investigations/compare?left=9&right=10")
    assert compare.status_code == 404
    assert captured["owner"] == TEST_USER["id"]


def test_list_snapshots_uses_session_owner_not_request_param(monkeypatch):
    captured = {}

    def fake_list(*, owner_user_id, **_kwargs):
        captured["owner"] = owner_user_id
        return []

    monkeypatch.setattr(investigations_api, "list_snapshots", fake_list)
    res = make_client(user=TEST_USER).get("/api/investigations?owner_user_id=8")
    assert res.status_code == 200
    assert captured["owner"] == TEST_USER["id"]


def test_list_investigation_snapshots_returns_items(monkeypatch):
    captured = {}

    def fake_list_snapshots(**kwargs):
        captured.update(kwargs)
        return [{"snapshot_id": 1, "repo_owner": "psf", "repo_name": "requests"}]

    monkeypatch.setattr(investigations_api, "list_snapshots", fake_list_snapshots)
    res = make_client(user=TEST_USER).get("/api/investigations?owner=PSF&repo=Requests&limit=10")

    assert res.status_code == 200
    body = res.get_json()
    assert body["count"] == 1
    assert body["items"][0]["snapshot_id"] == 1
    assert captured["owner"] == "PSF"
    assert captured["repo"] == "Requests"
    assert captured["limit"] == "10"


def test_list_investigation_snapshots_validates_filter_inputs(monkeypatch):
    monkeypatch.setattr(investigations_api, "list_snapshots", lambda **_kwargs: [])
    client = make_client(user=TEST_USER)

    res = client.get("/api/investigations?owner=psf")
    assert res.status_code == 400
    assert res.get_json()["error"]["code"] == "invalid_request"

    res = client.get("/api/investigations?url=https://gitlab.com/psf/requests")
    assert res.status_code == 400
    assert res.get_json()["error"]["code"] == "invalid_repo_url"

    res = client.get("/api/investigations?owner=bad owner&repo=requests")
    assert res.status_code == 400
    assert res.get_json()["error"]["code"] == "invalid_repo_url"


def test_list_investigation_snapshots_sanitizes_db_errors(monkeypatch):
    monkeypatch.setattr(investigations_api, "list_snapshots", lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("db password=secret")))
    res = make_client(user=TEST_USER).get("/api/investigations")

    assert res.status_code == 503
    assert res.get_json()["error"] == {
        "code": "history_unavailable",
        "message": "Saved investigation history could not be loaded.",
    }
    assert "secret" not in res.get_data(as_text=True)


def test_list_investigation_snapshots_hides_internal_config_errors(monkeypatch):
    monkeypatch.setattr(
        investigations_api,
        "list_snapshots",
        lambda **_kwargs: (_ for _ in ()).throw(ValueError("DB_PORT must be an integer.")),
    )
    res = make_client(user=TEST_USER).get("/api/investigations")

    assert res.status_code == 503
    assert res.get_json()["error"] == {
        "code": "history_unavailable",
        "message": "Saved investigation history could not be loaded.",
    }
    text = res.get_data(as_text=True)
    assert "DB_PORT" not in text
    assert "integer" not in text


def test_get_investigation_snapshot_returns_saved_report(monkeypatch):
    snapshot = {
        "snapshot_id": 7,
        "saved_at": "2024-01-02T00:00:00+00:00",
        "repo_owner": "psf",
        "repo_name": "requests",
        "report": {"repository": {"owner": "psf", "repo": "requests"}, "assessment": {"facts": []}},
    }
    monkeypatch.setattr(investigations_api, "get_snapshot", lambda snapshot_id, *, owner_user_id: snapshot if snapshot_id == 7 else None)

    res = make_client(user=TEST_USER).get("/api/investigations/7")
    assert res.status_code == 200
    body = res.get_json()
    assert body["snapshot_id"] == 7
    assert body["report"]["repository"]["repo"] == "requests"
    assert "snapshot_id" not in body["report"]


def test_get_investigation_snapshot_not_found_and_sanitized_error(monkeypatch):
    monkeypatch.setattr(investigations_api, "get_snapshot", lambda _snapshot_id, *, owner_user_id: None)
    res = make_client(user=TEST_USER).get("/api/investigations/999")
    assert res.status_code == 404
    assert res.get_json()["error"]["code"] == "snapshot_not_found"

    monkeypatch.setattr(investigations_api, "get_snapshot", lambda _snapshot_id, *, owner_user_id: (_ for _ in ()).throw(RuntimeError("db password=secret")))
    res = make_client(user=TEST_USER).get("/api/investigations/1")
    assert res.status_code == 503
    assert res.get_json()["error"] == {
        "code": "history_unavailable",
        "message": "The saved investigation could not be loaded.",
    }
    assert "secret" not in res.get_data(as_text=True)


def test_history_endpoints_never_invoke_github_collection(monkeypatch):
    def boom_client(*_args, **_kwargs):
        raise AssertionError("GitHubClient must not be used for history endpoints")

    def boom_collect(*_args, **_kwargs):
        raise AssertionError("collector must not be used for history endpoints")

    monkeypatch.setattr(investigations_api, "GitHubClient", boom_client)
    monkeypatch.setattr(investigations_api, "collect_core_evidence", boom_collect)
    monkeypatch.setattr(investigations_api, "collect_activity_evidence", boom_collect)
    monkeypatch.setattr(investigations_api, "collect_fork_evidence", boom_collect)
    monkeypatch.setattr(
        investigations_api,
        "list_snapshots",
        lambda **_kwargs: [{"snapshot_id": 1, "repo_owner": "psf", "repo_name": "requests"}],
    )
    monkeypatch.setattr(
        investigations_api,
        "get_snapshot",
        lambda snapshot_id, *, owner_user_id: {"snapshot_id": snapshot_id, "report": {"repository": {"owner": "psf", "repo": "requests"}}},
    )

    client = make_client(user=TEST_USER)
    list_res = client.get("/api/investigations?owner=psf&repo=requests")
    assert list_res.status_code == 200
    assert list_res.get_json()["count"] == 1

    get_res = client.get("/api/investigations/1")
    assert get_res.status_code == 200
    assert get_res.get_json()["snapshot_id"] == 1

def test_compare_investigation_snapshots_returns_deterministic_comparison(monkeypatch):
    left = {
        "snapshot_id": 1,
        "saved_at": "2024-01-01T00:00:00+00:00",
        "repo_owner": "psf",
        "repo_name": "requests",
        "target_owner": "psf",
        "target_repo": "requests",
        "repo_url": "https://github.com/psf/requests",
        "report": {
            "repository": {"owner": "psf", "repo": "requests", "url": "https://github.com/psf/requests", "source_api_url": "https://api.github.com/repos/psf/requests", "archived": False, "disabled": False, "pushed_at": "2024-01-01T00:00:00Z", "open_issues_count": 1, "default_branch": "main", "license": {"name": "MIT", "spdx_id": "MIT"}},
            "readme": {"present": True, "source_api_url": "https://api.github.com/repos/psf/requests/readme"},
            "languages": {"available": True, "source_api_url": "https://api.github.com/repos/psf/requests/languages"},
            "activity": {
                "commits": {"status": "ok", "source_api_url": "https://api.github.com/repos/psf/requests/commits?per_page=30", "items": []},
                "issues": {"status": "ok", "source_api_url": "https://api.github.com/repos/psf/requests/issues?per_page=30&state=all", "counts": {"open": 1, "closed": 0}},
                "pull_requests": {"status": "ok", "source_api_url": "https://api.github.com/repos/psf/requests/pulls?per_page=30&state=all", "counts": {"open": 0, "closed": 0}},
                "releases": {"status": "ok", "source_api_url": "https://api.github.com/repos/psf/requests/releases?per_page=30", "items": []},
                "tags": {"status": "ok", "source_api_url": "https://api.github.com/repos/psf/requests/tags?per_page=30", "items": []},
                "contributors": {"status": "ok", "source_api_url": "https://api.github.com/repos/psf/requests/contributors?per_page=30&anon=1", "items": []},
            },
            "forks": {"status": "ok", "source_api_url": "https://api.github.com/repos/psf/requests/forks?per_page=30&sort=newest", "items": []},
        },
    }
    right = copy.deepcopy(left)
    right["snapshot_id"] = 2
    right["saved_at"] = "2024-01-02T00:00:00+00:00"
    right["report"]["repository"]["pushed_at"] = "2024-02-01T00:00:00Z"
    monkeypatch.setattr(investigations_api, "get_snapshot", lambda sid, *, owner_user_id: left if sid == 1 else right if sid == 2 else None)

    res = make_client(user=TEST_USER).get("/api/investigations/compare?left=1&right=2")

    assert res.status_code == 200
    body = res.get_json()
    assert body["repository"]["identity"] == "psf/requests"
    rows = {r["field_id"]: r for r in body["comparisons"]}
    assert rows["repository.pushed_at"]["status"] == "changed"
    assert rows["repository.archived"]["status"] == "unchanged"
    assert body["summary"]["total_fields"] == len(body["comparisons"])


def test_compare_investigation_snapshots_validates_inputs_and_missing(monkeypatch):
    client = make_client(user=TEST_USER)

    res = client.get("/api/investigations/compare?left=1")
    assert res.status_code == 400
    assert res.get_json()["error"]["code"] == "invalid_request"

    res = client.get("/api/investigations/compare?left=1&right=1")
    assert res.status_code == 400
    assert "different" in res.get_json()["error"]["message"].lower()

    monkeypatch.setattr(investigations_api, "get_snapshot", lambda _sid, *, owner_user_id: None)
    res = client.get("/api/investigations/compare?left=1&right=2")
    assert res.status_code == 404
    body = res.get_json()
    assert body["error"]["code"] == "snapshot_not_found"
    assert body["error"]["missing_snapshot_ids"] == [1, 2]


def test_compare_investigation_snapshots_rejects_different_repos_and_sanitizes_errors(monkeypatch):
    left = {"snapshot_id": 1, "repo_owner": "psf", "repo_name": "requests", "report": {"repository": {"owner": "psf", "repo": "requests"}}}
    right = {"snapshot_id": 2, "repo_owner": "other", "repo_name": "repo", "report": {"repository": {"owner": "other", "repo": "repo"}}}
    monkeypatch.setattr(investigations_api, "get_snapshot", lambda sid, *, owner_user_id: left if sid == 1 else right)

    res = make_client(user=TEST_USER).get("/api/investigations/compare?left=1&right=2")
    assert res.status_code == 400
    assert res.get_json()["error"] == {
        "code": "different_repositories",
        "message": "Snapshots must belong to the same repository.",
    }

    monkeypatch.setattr(investigations_api, "get_snapshot", lambda _sid: (_ for _ in ()).throw(RuntimeError("db password=secret")))
    res = make_client(user=TEST_USER).get("/api/investigations/compare?left=1&right=2")
    assert res.status_code == 503
    assert res.get_json()["error"] == {
        "code": "history_unavailable",
        "message": "Saved investigation snapshots could not be loaded for comparison.",
    }
    assert "secret" not in res.get_data(as_text=True)


def test_compare_endpoint_never_invokes_github_collection(monkeypatch):
    def boom_client(*_args, **_kwargs):
        raise AssertionError("GitHubClient must not be used for compare endpoint")

    def boom_collect(*_args, **_kwargs):
        raise AssertionError("collector must not be used for compare endpoint")

    left = {
        "snapshot_id": 1, "repo_owner": "psf", "repo_name": "requests", "target_owner": "psf", "target_repo": "requests",
        "report": {"repository": {"owner": "psf", "repo": "requests", "url": "https://github.com/psf/requests", "source_api_url": "https://api.github.com/repos/psf/requests", "archived": False}},
    }
    right = copy.deepcopy(left)
    right["snapshot_id"] = 2

    monkeypatch.setattr(investigations_api, "GitHubClient", boom_client)
    monkeypatch.setattr(investigations_api, "collect_core_evidence", boom_collect)
    monkeypatch.setattr(investigations_api, "collect_activity_evidence", boom_collect)
    monkeypatch.setattr(investigations_api, "collect_fork_evidence", boom_collect)
    monkeypatch.setattr(investigations_api, "get_snapshot", lambda sid, *, owner_user_id: left if sid == 1 else right)

    res = make_client(user=TEST_USER).get("/api/investigations/compare?left=1&right=2")
    assert res.status_code == 200
    assert res.get_json()["repository"]["identity"] == "psf/requests"
