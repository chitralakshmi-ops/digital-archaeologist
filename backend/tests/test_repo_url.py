from app.services.repo_url import parse_github_repo_url


def test_accepts_valid_github_repo_url():
    ref, err = parse_github_repo_url("https://github.com/psf/requests")
    assert err is None
    assert ref is not None
    assert ref.owner == "psf"
    assert ref.repo == "requests"
    assert ref.url == "https://github.com/psf/requests"


def test_normalizes_trailing_slash_and_git_suffix():
    ref, err = parse_github_repo_url("https://github.com/psf/requests.git/")
    assert err is None
    assert ref is not None
    assert ref.url == "https://github.com/psf/requests"


def test_rejects_non_github_host():
    ref, err = parse_github_repo_url("https://gitlab.com/psf/requests")
    assert ref is None
    assert "github.com" in (err or "")


def test_rejects_missing_repo():
    ref, err = parse_github_repo_url("https://github.com/psf")
    assert ref is None
    assert err


def test_rejects_subpage_url():
    ref, err = parse_github_repo_url("https://github.com/psf/requests/issues/1")
    assert ref is None
    assert "root URL" in (err or "")


def test_requires_https():
    ref, err = parse_github_repo_url("http://github.com/psf/requests")
    assert ref is None
    assert "https" in (err or "").lower()


def test_repo_identity_keys_are_case_insensitive_for_same_repo():
    ref, err = parse_github_repo_url("https://github.com/PSF/Requests")
    assert err is None
    assert ref is not None
    assert ref.owner == "PSF"
    assert ref.repo == "Requests"
    assert ref.owner_key == "psf"
    assert ref.repo_key == "requests"
    assert ref.identity_key == ("psf", "requests")