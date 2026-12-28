"""Unit tests for the GitHub REST client using mocked HTTP responses."""

import importlib
import io
import json
from urllib import error, request

import dotenv
import pytest

from app import config as config_module
from app.services import github_client
from app.services.github_client import (
    GitHubClient,
    GitHubClientError,
    GitHubNotFoundError,
    GitHubRateLimitError,
    GitHubServerError,
    GitHubTimeoutError,
    _SafeGitHubRedirectHandler,
)


class FakeResponse:
    """Minimal stand-in for urllib's HTTPResponse."""

    def __init__(self, data=None, *, status=200, headers=None, raw=None):
        self._raw = raw if raw is not None else (json.dumps(data).encode("utf-8") if data is not None else b"")
        self.status = status
        self.headers = headers or {}

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class FailingResponse:
    """Response whose body cannot be read."""

    status = 200
    headers = {}

    def read(self):
        raise OSError("connection reset while reading")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class FailingBody:
    """HTTPError body whose read fails."""

    def read(self):
        raise OSError("connection reset while reading error")


class FakeUrlopen:
    """Records requests and returns queued responses or exceptions."""

    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    def __call__(self, req, timeout=None):
        self.calls.append((req, timeout))
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def make_http_error(status, *, body=None, headers=None):
    raw = json.dumps(body).encode("utf-8") if body is not None else b""
    return error.HTTPError(
        "https://api.github.com/test",
        status,
        "mocked error",
        headers or {},
        io.BytesIO(raw),
    )


def make_client(*results, token="", **kwargs):
    fake_urlopen = FakeUrlopen(*results)
    client = GitHubClient(token=token, urlopen=fake_urlopen, sleep=lambda _seconds: None, **kwargs)
    return client, fake_urlopen


def next_link(url, rel="next"):
    return f'<{url}>; rel="{rel}"'


# --- Configuration ---


def test_config_has_optional_github_token(monkeypatch):
    # Reloading app.config normally calls load_dotenv() on the repo-root .env,
    # which would restore a developer's local token after the env var is removed.
    # Disable .env loading for this test so only the test's env vars are read.
    monkeypatch.setattr(dotenv, "load_dotenv", lambda *args, **kwargs: False)
    monkeypatch.setenv("GITHUB_TOKEN", "test-only-secret")
    loaded = importlib.reload(config_module)
    try:
        assert loaded.Config.GITHUB_TOKEN == "test-only-secret"
    finally:
        monkeypatch.delenv("GITHUB_TOKEN", raising=False)
        restored = importlib.reload(config_module)
    assert restored.Config.GITHUB_TOKEN == ""


def test_client_reads_config_token_when_not_passed(monkeypatch):
    monkeypatch.setattr(github_client.Config, "GITHUB_TOKEN", "secret-from-config")
    fake = FakeUrlopen(FakeResponse({"ok": True}))
    client = GitHubClient(urlopen=fake, sleep=lambda _s: None)
    client.get("/repos/psf/requests")
    assert fake.calls[0][0].get_header("Authorization") == "Bearer secret-from-config"


# --- Basic requests and headers ---


def test_get_builds_url_and_safe_headers_without_token():
    client, fake = make_client(FakeResponse({"name": "requests"}))
    response = client.get("/repos/psf/requests", params={"per_page": 5})

    assert response.status_code == 200
    assert response.data == {"name": "requests"}
    req, timeout = fake.calls[0]
    assert req.full_url == "https://api.github.com/repos/psf/requests?per_page=5"
    assert req.get_method() == "GET"
    assert req.get_header("Authorization") is None
    assert req.get_header("Accept") == "application/vnd.github+json"
    assert req.get_header("X-github-api-version") == "2022-11-28"
    assert req.get_header("User-agent").startswith("digital-archaeologist/")
    assert timeout == 10


def test_get_sends_bearer_token_only_in_header_and_never_in_errors():
    secret = "ghp_never_log_me"
    client, fake = make_client(
        make_http_error(401, body={"message": "Bad credentials"}),
        token=secret,
    )
    with pytest.raises(GitHubClientError) as exc_info:
        client.get("/repos/psf/requests")
    err = exc_info.value
    assert err.code == "auth_error"
    assert err.status_code == 401
    assert secret not in str(err)
    assert secret not in json.dumps(err.details)
    assert fake.calls[0][0].get_header("Authorization") == f"Bearer {secret}"


def test_get_rejects_unsafe_path():
    client, fake = make_client()
    with pytest.raises(ValueError):
        client.get("repos/psf/requests")
    assert fake.calls == []


# --- Security: redirects, unsafe URLs, host validation ---


def _safe_redirect_handler(client):
    opener = getattr(client._urlopen, "__self__", client._urlopen)
    return next(
        handler for handler in opener.handlers
        if isinstance(handler, _SafeGitHubRedirectHandler)
    )


def test_external_redirect_is_blocked_by_default_opener():
    secret = "ghp_redirect_secret"
    client = GitHubClient(token=secret)
    handler = _safe_redirect_handler(client)
    req = request.Request(
        "https://api.github.com/repos/psf/requests",
        headers={"Authorization": f"Bearer {secret}"},
    )

    with pytest.raises(GitHubClientError) as exc_info:
        handler.redirect_request(req, io.BytesIO(b""), 302, "Found", {}, "https://evil.example/steal")

    assert exc_info.value.code == "unsafe_redirect"
    assert secret not in str(exc_info.value)


def test_http_downgrade_redirect_is_blocked_by_default_opener():
    secret = "ghp_downgrade_secret"
    client = GitHubClient(token=secret)
    handler = _safe_redirect_handler(client)
    req = request.Request(
        "https://api.github.com/repos/psf/requests",
        headers={"Authorization": f"Bearer {secret}"},
    )

    with pytest.raises(GitHubClientError) as exc_info:
        handler.redirect_request(
            req, io.BytesIO(b""), 302, "Found", {}, "http://api.github.com/repos/psf/requests"
        )

    assert exc_info.value.code == "unsafe_redirect"
    assert secret not in str(exc_info.value)


def test_safe_redirect_keeps_authorization_only_on_https_github_host():
    secret = "ghp_allowed_secret"
    client = GitHubClient(token=secret)
    handler = _safe_redirect_handler(client)
    req = request.Request(
        "https://api.github.com/repos/psf/requests",
        headers={"Authorization": f"Bearer {secret}"},
    )

    redirected = handler.redirect_request(
        req, io.BytesIO(b""), 302, "Found", {}, "https://API.GitHub.COM/repos/psf/requests?page=2"
    )

    assert redirected.full_url == "https://API.GitHub.COM/repos/psf/requests?page=2"
    assert redirected.get_header("Authorization") == f"Bearer {secret}"


def test_request_json_refuses_unsafe_urls_even_with_custom_opener():
    client, fake = make_client()
    bad_urls = [
        "http://api.github.com/repos/psf/requests",
        "https://evil.example/repos/psf/requests",
        "https://api.github.com:8443/repos/psf/requests",
        "https://user@api.github.com/repos/psf/requests",
        "https://api.github.com:notaport/repos/psf/requests",
    ]
    for bad_url in bad_urls:
        with pytest.raises(GitHubClientError) as exc_info:
            client._request_json("GET", bad_url)
        assert exc_info.value.code == "unsafe_url"
    assert fake.calls == []


def test_same_host_validates_https_normalized_host_and_port():
    client, _ = make_client()
    assert client._same_host("https://api.github.com/repos/psf/requests") is True
    assert client._same_host("https://API.GitHub.COM/repos/psf/requests?page=2") is True
    assert client._same_host("https://api.github.com:443/repos/psf/requests") is True
    assert client._same_host("http://api.github.com/repos/psf/requests") is False
    assert client._same_host("https://api.github.com:8443/repos/psf/requests") is False
    assert client._same_host("https://user@api.github.com/repos/psf/requests") is False
    assert client._same_host("https://api.github.com.evil.example/repos/psf/requests") is False
    assert client._same_host("https://api.github.com:notaport/repos/psf/requests") is False


# --- HTTP errors and rate limits ---


def test_404_raises_not_found_error():
    client, _ = make_client(make_http_error(404, body={"message": "Not Found"}))
    with pytest.raises(GitHubNotFoundError) as exc_info:
        client.get("/repos/psf/does-not-exist")
    assert exc_info.value.status_code == 404
    assert "not found" in str(exc_info.value).lower()


def test_primary_rate_limit_raises_rate_limit_error_with_reset():
    client, fake = make_client(
        make_http_error(
            403,
            body={"message": "API rate limit exceeded"},
            headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1700000000"},
        ),
        max_retries=3,
    )
    with pytest.raises(GitHubRateLimitError) as exc_info:
        client.get("/rate_limit")
    assert exc_info.value.code == "rate_limit"
    assert exc_info.value.status_code == 403
    assert exc_info.value.reset_at == 1700000000
    assert len(fake.calls) == 1  # Do not retry rate limits inside one request.


def test_429_raises_rate_limit_error_with_retry_after():
    client, _ = make_client(
        make_http_error(429, body={"message": "Too many requests"}, headers={"Retry-After": "30"})
    )
    with pytest.raises(GitHubRateLimitError) as exc_info:
        client.get("/repos/psf/requests")
    assert exc_info.value.status_code == 429
    assert exc_info.value.retry_after == 30


def test_secondary_rate_limit_403_is_detected():
    client, _ = make_client(
        make_http_error(403, body={"message": "You have exceeded a secondary rate limit."})
    )
    with pytest.raises(GitHubRateLimitError) as exc_info:
        client.get("/repos/psf/requests")
    assert exc_info.value.code == "rate_limit"


def test_other_403_raises_forbidden_error():
    client, _ = make_client(make_http_error(403, body={"message": "Resource not accessible"}))
    with pytest.raises(GitHubClientError) as exc_info:
        client.get("/repos/psf/requests")
    assert exc_info.value.code == "forbidden"
    assert exc_info.value.status_code == 403


# --- Retries, server errors, timeouts, network ---


def test_5xx_is_retried_then_succeeds():
    sleeps = []
    client, fake = make_client(
        make_http_error(502, body={"message": "Bad Gateway"}),
        FakeResponse({"name": "requests"}),
        max_retries=1,
    )
    client._sleep = sleeps.append
    response = client.get("/repos/psf/requests")
    assert response.data == {"name": "requests"}
    assert len(fake.calls) == 2
    assert sleeps == [0.1]


def test_persistent_5xx_raises_server_error():
    client, fake = make_client(
        make_http_error(503, body={"message": "Service Unavailable"}),
        make_http_error(503, body={"message": "Service Unavailable"}),
        max_retries=1,
    )
    with pytest.raises(GitHubServerError) as exc_info:
        client.get("/repos/psf/requests")
    assert exc_info.value.status_code == 503
    assert len(fake.calls) == 2


def test_timeout_is_retried_and_then_raises_timeout_error():
    client, fake = make_client(
        error.URLError(TimeoutError("timed out")),
        error.URLError(TimeoutError("timed out")),
        max_retries=1,
    )
    with pytest.raises(GitHubTimeoutError) as exc_info:
        client.get("/repos/psf/requests")
    assert exc_info.value.code == "timeout"
    assert len(fake.calls) == 2


def test_network_error_is_wrapped():
    client, _ = make_client(error.URLError("unreachable"), max_retries=0)
    with pytest.raises(GitHubClientError) as exc_info:
        client.get("/repos/psf/requests")
    assert exc_info.value.code == "network_error"


# --- Malformed responses and safe body handling ---


def test_malformed_json_in_success_raises_invalid_response():
    raw = b"{not json"
    client, _ = make_client(FakeResponse(raw=raw), token="ghp_malformed_secret")
    with pytest.raises(GitHubClientError) as exc_info:
        client.get("/repos/psf/requests")
    err = exc_info.value
    assert err.code == "invalid_response"
    assert err.details == {}
    assert "not json" not in str(err)
    assert "ghp_malformed_secret" not in str(err)


def test_invalid_utf8_in_success_raises_invalid_response():
    client, _ = make_client(FakeResponse(raw=b"\xff\xfe"))
    with pytest.raises(GitHubClientError) as exc_info:
        client.get("/repos/psf/requests")
    assert exc_info.value.code == "invalid_response"
    assert exc_info.value.details == {}


def test_error_body_read_failure_is_handled_safely():
    broken_error = error.HTTPError("https://api.github.com/test", 502, "mocked", {}, FailingBody())
    client, _ = make_client(broken_error, max_retries=0)
    with pytest.raises(GitHubServerError) as exc_info:
        client.get("/repos/psf/requests")
    assert exc_info.value.status_code == 502
    assert exc_info.value.details == {}
    assert "connection reset" not in str(exc_info.value)


def test_successful_response_read_failure_is_handled_safely():
    client, _ = make_client(FailingResponse())
    with pytest.raises(GitHubClientError) as exc_info:
        client.get("/repos/psf/requests")
    assert exc_info.value.code == "network_error"
    assert "connection reset" not in str(exc_info.value)


# --- Pagination ---


def test_get_all_follows_next_links_until_end():
    page1 = "https://api.github.com/repos/psf/requests/issues?page=2"
    page2 = "https://api.github.com/repos/psf/requests/issues?page=3"
    client, fake = make_client(
        FakeResponse([{"number": 1}], headers={"Link": next_link(page1)}),
        FakeResponse([{"number": 2}], headers={"Link": next_link(page2)}),
        FakeResponse([{"number": 3}], headers={}),
    )
    result = client.get_all("/repos/psf/requests/issues", params={"state": "open"})

    assert result.items == [{"number": 1}, {"number": 2}, {"number": 3}]
    assert result.pages_fetched == 3
    assert result.truncated is False
    assert fake.calls[0][0].full_url.endswith("?state=open")
    assert fake.calls[1][0].full_url == page1
    assert fake.calls[2][0].full_url == page2


def test_get_all_stops_at_max_pages_and_marks_truncated():
    page2 = "https://api.github.com/repos/psf/requests/issues?page=2"
    client, fake = make_client(
        FakeResponse([{"number": 1}], headers={"Link": next_link(page2)}),
        FakeResponse([{"number": 2}], headers={"Link": next_link(page2)}),
    )
    result = client.get_all("/repos/psf/requests/issues", max_pages=2)
    assert result.items == [{"number": 1}, {"number": 2}]
    assert result.pages_fetched == 2
    assert result.truncated is True
    assert len(fake.calls) == 2


def test_get_all_ignores_external_next_link():
    external = "https://example.com/page=2"
    client, fake = make_client(
        FakeResponse([{"number": 1}], headers={"Link": next_link(external)}),
    )
    result = client.get_all("/repos/psf/requests/issues")
    assert result.items == [{"number": 1}]
    assert result.pages_fetched == 1
    assert result.truncated is False
    assert len(fake.calls) == 1


def test_get_all_ignores_http_downgrade_next_link():
    downgrade = "http://api.github.com/repos/psf/requests/issues?page=2"
    client, fake = make_client(
        FakeResponse([{"number": 1}], headers={"Link": next_link(downgrade)}),
    )
    result = client.get_all("/repos/psf/requests/issues")
    assert result.items == [{"number": 1}]
    assert result.pages_fetched == 1
    assert result.truncated is False
    assert len(fake.calls) == 1


def test_get_all_follows_mixed_case_github_next_link():
    page2 = "https://API.GitHub.COM/repos/psf/requests/issues?page=2"
    client, fake = make_client(
        FakeResponse([{"number": 1}], headers={"Link": next_link(page2)}),
        FakeResponse([{"number": 2}]),
    )
    result = client.get_all("/repos/psf/requests/issues")
    assert result.items == [{"number": 1}, {"number": 2}]
    assert result.pages_fetched == 2
    assert fake.calls[1][0].full_url == page2


def test_get_all_parses_link_with_comma_in_url():
    page2 = "https://api.github.com/repos/psf/requests/issues?q=bug,help&page=2"
    link = (
        '<https://api.github.com/repos/psf/requests/issues?q=bug,help&page=1>; rel="prev", '
        f'{next_link(page2)}'
    )
    client, fake = make_client(
        FakeResponse([{"number": 1}], headers={"Link": link}),
        FakeResponse([{"number": 2}]),
    )
    result = client.get_all("/repos/psf/requests/issues")
    assert result.items == [{"number": 1}, {"number": 2}]
    assert fake.calls[1][0].full_url == page2


def test_get_all_rejects_non_list_response():
    client, _ = make_client(FakeResponse({"message": "not a list"}))
    with pytest.raises(GitHubClientError) as exc_info:
        client.get_all("/repos/psf/requests")
    assert exc_info.value.code == "unexpected_response"
