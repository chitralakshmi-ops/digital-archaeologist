"""Small GitHub REST API client for public repository data.

Uses only the Python standard library. The optional GITHUB_TOKEN is read from
Config and sent in the Authorization header only. It is never logged, printed,
or included in exception messages. Redirects and pagination links are restricted
to HTTPS on api.github.com so the token cannot be sent elsewhere.

This client is a foundation for later ingestion work: it handles requests,
HTTP errors, rate limits, timeouts, and pagination, but does not yet collect
or analyze repository data.
"""

from __future__ import annotations

import http.client
import json
import re
import socket
import time
from dataclasses import dataclass
from typing import Any, Callable, Mapping
from urllib import error, parse, request

from app.config import Config

API_BASE_URL = "https://api.github.com"
DEFAULT_TIMEOUT_SECONDS = 10
DEFAULT_MAX_RETRIES = 1
DEFAULT_MAX_PAGES = 10
BACKOFF_SECONDS = 0.1
USER_AGENT = "digital-archaeologist/0.1 (public repo investigation)"
ACCEPT_HEADER = "application/vnd.github+json"
GITHUB_API_VERSION = "2022-11-28"
_LINK_NEXT_RE = re.compile(r'<([^>]+)>\s*;\s*rel="?next"?', re.IGNORECASE)


class GitHubClientError(Exception):
    """Base error for GitHub API problems (safe to show to a user)."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        code: str = "github_error",
        details: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.details = details or {}


class GitHubNotFoundError(GitHubClientError):
    """Raised when GitHub returns 404 (missing, private, or absent resource)."""


class GitHubRateLimitError(GitHubClientError):
    """Raised when GitHub reports primary or secondary rate limiting."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        reset_at: int | None = None,
        retry_after: int | None = None,
        details: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message, status_code=status_code, code="rate_limit", details=details)
        self.reset_at = reset_at
        self.retry_after = retry_after


class GitHubServerError(GitHubClientError):
    """Raised for temporary 5xx responses from GitHub."""


class GitHubTimeoutError(GitHubClientError):
    """Raised when a request to GitHub times out."""


@dataclass(frozen=True)
class GitHubResponse:
    """One successful GitHub API response."""

    data: Any
    headers: Mapping[str, str]
    url: str
    status_code: int


@dataclass(frozen=True)
class PagedResult:
    """Combined items from one or more paginated GitHub API responses."""

    items: list[Any]
    pages_fetched: int
    truncated: bool
    headers: Mapping[str, str]


def _lower_headers(headers: Mapping[str, str] | None) -> dict[str, str]:
    """Normalize HTTP header names to lowercase for simple lookup."""
    if not headers:
        return {}
    return {str(name).lower(): str(value) for name, value in headers.items()}


def _int_or_none(value: str | None) -> int | None:
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


def _safe_error_details(raw_body: bytes) -> dict[str, str]:
    """Keep only safe, non-secret fields from a GitHub error body."""
    if not raw_body:
        return {}
    try:
        payload = json.loads(raw_body.decode("utf-8", errors="replace"))
    except (ValueError, UnicodeDecodeError):
        return {}
    if not isinstance(payload, dict):
        return {}
    details: dict[str, str] = {}
    for key in ("message", "documentation_url"):
        value = payload.get(key)
        if isinstance(value, str):
            details[key] = value
    return details


def _is_rate_limit(status_code: int | None, headers: Mapping[str, str], details: Mapping[str, str]) -> bool:
    if status_code == 429:
        return True
    if status_code != 403:
        return False
    if headers.get("x-ratelimit-remaining") == "0":
        return True
    message = details.get("message", "").lower()
    return "rate limit" in message or "abuse detection" in message


def _normalized_port(parsed: parse.ParseResult) -> int:
    """Return the port with HTTPS/HTTP defaults applied."""
    return parsed.port or (443 if parsed.scheme == "https" else 80)


class _SafeGitHubRedirectHandler(request.HTTPRedirectHandler):
    """Stop urllib from forwarding Authorization headers to unsafe locations."""

    def __init__(self, is_safe_url: Callable[[str], bool]) -> None:
        self._is_safe_url = is_safe_url

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not self._is_safe_url(newurl):
            raise GitHubClientError(
                "GitHub redirected to an unsafe location; the request was stopped.",
                code="unsafe_redirect",
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class GitHubClient:
    """Make GET requests to the public GitHub REST API with central error handling."""

    def __init__(
        self,
        token: str | None = None,
        *,
        api_base_url: str = API_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        urlopen: Callable[..., Any] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        # Passing token="" explicitly disables authentication (useful in tests).
        chosen_token = Config.GITHUB_TOKEN if token is None else token
        self._token = chosen_token.strip()
        self.api_base_url = api_base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max(0, max_retries)
        self.backoff_seconds = BACKOFF_SECONDS
        self._sleep = sleep
        self._urlopen = urlopen or request.build_opener(
            _SafeGitHubRedirectHandler(self._same_host)
        ).open

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": ACCEPT_HEADER,
            "X-GitHub-Api-Version": GITHUB_API_VERSION,
            "User-Agent": USER_AGENT,
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    def _build_url(self, path: str, params: Mapping[str, Any] | None = None) -> str:
        if not isinstance(path, str) or not path.startswith("/") or "?" in path:
            raise ValueError("Pass a relative API path starting with '/' and put query values in params.")
        url = f"{self.api_base_url}{path}"
        if params:
            url = f"{url}?{parse.urlencode(params)}"
        return url

    def _same_host(self, url: str) -> bool:
        """Allow only HTTPS on the configured GitHub host and port (case-insensitive)."""
        try:
            wanted = parse.urlparse(self.api_base_url)
            parsed = parse.urlparse(url)
            if (
                parsed.scheme != "https"
                or parsed.username is not None
                or parsed.password is not None
            ):
                return False
            return (
                (parsed.hostname or "").lower() == (wanted.hostname or "").lower()
                and _normalized_port(parsed) == _normalized_port(wanted)
            )
        except ValueError:
            return False

    def _next_page_url(self, headers: Mapping[str, str]) -> str | None:
        """Read a safe 'next' link from GitHub's Link header, if present."""
        link_header = headers.get("link")
        if not link_header:
            return None
        match = _LINK_NEXT_RE.search(link_header)
        if not match:
            return None
        next_url = match.group(1).strip()
        return next_url if self._same_host(next_url) else None

    def _read_error_body(self, http_err: error.HTTPError) -> bytes:
        """Read an error body safely; return empty bytes if reading fails."""
        if not hasattr(http_err, "read"):
            return b""
        try:
            return http_err.read()
        except (OSError, ValueError, http.client.IncompleteRead):
            return b""

    def _handle_http_error(self, http_err: error.HTTPError) -> GitHubClientError:
        status = http_err.code
        headers = _lower_headers(http_err.headers)
        details = _safe_error_details(self._read_error_body(http_err))
        message = details.get("message") or f"GitHub API returned HTTP {status}."

        if _is_rate_limit(status, headers, details):
            return GitHubRateLimitError(
                "GitHub API rate limit reached. Wait until the reset time before retrying.",
                status_code=status,
                reset_at=_int_or_none(headers.get("x-ratelimit-reset")),
                retry_after=_int_or_none(headers.get("retry-after")),
                details=details,
            )
        if status == 404:
            return GitHubNotFoundError(
                "GitHub resource not found. It may not exist, may be private, or the requested file may be absent.",
                status_code=404,
                details=details,
            )
        if status == 401:
            return GitHubClientError(
                "GitHub rejected the request. Check the configured GITHUB_TOKEN.",
                status_code=401,
                code="auth_error",
                details=details,
            )
        if status == 403:
            return GitHubClientError(
                details.get("message") or "GitHub denied access to this resource.",
                status_code=403,
                code="forbidden",
                details=details,
            )
        if status is not None and status >= 500:
            return GitHubServerError(
                f"GitHub API is temporarily unavailable (HTTP {status}).",
                status_code=status,
                details=details,
            )
        return GitHubClientError(message, status_code=status, details=details)

    def _handle_network_error(self, net_err: Exception) -> GitHubClientError:
        reason = getattr(net_err, "reason", None)
        is_timeout = isinstance(net_err, (TimeoutError, socket.timeout)) or isinstance(
            reason, (TimeoutError, socket.timeout)
        )
        if is_timeout:
            return GitHubTimeoutError("The request to GitHub timed out.", code="timeout")
        return GitHubClientError("Could not connect to the GitHub API.", code="network_error")

    def _request_json(self, method: str, url: str) -> GitHubResponse:
        if not self._same_host(url):
            raise GitHubClientError("Refusing to call an unsafe URL.", code="unsafe_url")

        for attempt in range(self.max_retries + 1):
            req = request.Request(url, headers=self._headers(), method=method)
            try:
                with self._urlopen(req, timeout=self.timeout) as response:
                    try:
                        raw_body = response.read()
                    except (OSError, TimeoutError, socket.timeout, http.client.IncompleteRead):
                        raise GitHubClientError(
                            "Could not read the GitHub response.",
                            code="network_error",
                        ) from None
                    try:
                        data = json.loads(raw_body.decode("utf-8")) if raw_body.strip() else None
                    except (UnicodeDecodeError, ValueError):
                        raise GitHubClientError(
                            "GitHub returned a malformed response.",
                            status_code=response.status,
                            code="invalid_response",
                        ) from None
                    return GitHubResponse(
                        data=data,
                        headers=_lower_headers(response.headers),
                        url=url,
                        status_code=response.status,
                    )
            except error.HTTPError as http_err:
                client_error = self._handle_http_error(http_err)
                if isinstance(client_error, GitHubServerError) and attempt < self.max_retries:
                    self._sleep(self.backoff_seconds * (attempt + 1))
                    continue
                raise client_error from http_err
            except (error.URLError, TimeoutError, socket.timeout) as net_err:
                client_error = self._handle_network_error(net_err)
                if isinstance(client_error, GitHubTimeoutError) and attempt < self.max_retries:
                    self._sleep(self.backoff_seconds * (attempt + 1))
                    continue
                raise client_error from net_err

    def get(self, path: str, params: Mapping[str, Any] | None = None) -> GitHubResponse:
        """Make one GET request to a GitHub REST API path (for example '/repos/psf/requests')."""
        return self._request_json("GET", self._build_url(path, params))

    def get_all(
        self,
        path: str,
        params: Mapping[str, Any] | None = None,
        max_pages: int = DEFAULT_MAX_PAGES,
    ) -> PagedResult:
        """Collect list items across GitHub 'next' links, up to max_pages.

        Sets truncated=True when more pages exist but the page limit was reached.
        """
        if max_pages < 1:
            raise ValueError("max_pages must be at least 1.")

        items: list[Any] = []
        next_url: str | None = None
        pages_fetched = 0
        last_headers: Mapping[str, str] = {}

        while True:
            response = (
                self._request_json("GET", next_url)
                if next_url
                else self.get(path, params=params)
            )
            last_headers = response.headers
            if not isinstance(response.data, list):
                raise GitHubClientError(
                    "Expected a list response from a paginated GitHub endpoint.",
                    status_code=response.status_code,
                    code="unexpected_response",
                )
            items.extend(response.data)
            pages_fetched += 1
            next_url = self._next_page_url(response.headers)
            if not next_url or pages_fetched >= max_pages:
                break

        return PagedResult(
            items=items,
            pages_fetched=pages_fetched,
            truncated=bool(next_url),
            headers=last_headers,
        )
