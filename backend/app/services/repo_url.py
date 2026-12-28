import re
from dataclasses import dataclass
from urllib.parse import urlparse

GITHUB_HOST = "github.com"
# GitHub owner/repo names allow alphanumerics, hyphens, underscores, and dots.
NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


@dataclass(frozen=True)
class RepoRef:
    owner: str
    repo: str
    url: str  # normalized canonical URL

    @property
    def owner_key(self) -> str:
        """Normalized owner identity for case-insensitive same-repo matching."""
        return self.owner.casefold()

    @property
    def repo_key(self) -> str:
        """Normalized repo identity for case-insensitive same-repo matching."""
        return self.repo.casefold()

    @property
    def identity_key(self) -> tuple[str, str]:
        return (self.owner_key, self.repo_key)


def parse_github_repo_url(raw_url: str) -> tuple[RepoRef | None, str | None]:
    """Validate and normalize a public GitHub repository URL.

    Returns (repo_ref, error_message). Never guesses intent or repo existence.
    """
    if raw_url is None or not str(raw_url).strip():
        return None, "A GitHub repository URL is required."

    value = str(raw_url).strip()
    parsed = urlparse(value)

    if parsed.scheme.lower() != "https":
        return None, "Use an https GitHub repository URL (for example: https://github.com/owner/repo)."
    if parsed.netloc.lower() not in {GITHUB_HOST, f"www.{GITHUB_HOST}"}:
        return None, "Only public github.com repository URLs are supported."
    if parsed.query or parsed.fragment:
        return None, "Provide a base repository URL without query parameters or fragments."

    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 2:
        return None, "URL must include both owner and repository name (https://github.com/owner/repo)."
    if len(parts) > 2:
        # Avoid ambiguous deep links (issues, tree, blob) in Phase 1A.
        return None, "Provide the repository root URL (https://github.com/owner/repo), not a subpage."

    owner, repo = parts[0], parts[1]
    if repo.lower().endswith(".git"):
        repo = repo[:-4]

    if not NAME_RE.match(owner) or not NAME_RE.match(repo):
        return None, "Owner or repository name contains unsupported characters."
    if owner.lower() in {"orgs", "users", "settings", "login", "logout"}:
        return None, "That URL does not point to a repository."

    normalized = f"https://{GITHUB_HOST}/{owner}/{repo}"
    return RepoRef(owner=owner, repo=repo, url=normalized), None