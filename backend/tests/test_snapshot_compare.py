"""Unit tests for deterministic snapshot comparison (no DB/GitHub)."""

from __future__ import annotations

from app.services.snapshot_compare import compare_snapshots


def _snapshot(*, sid, owner="OctoCat", repo="Hello-World", url="https://github.com/OctoCat/Hello-World", report):
    return {
        "snapshot_id": sid,
        "saved_at": f"2024-01-0{sid}T00:00:00+00:00",
        "source_collected_at": "2024-01-01T00:00:00+00:00",
        "repo_owner": owner.lower(),
        "repo_name": repo.lower(),
        "repo_url": url,
        "target_owner": owner,
        "target_repo": repo,
        "report": report,
    }


def _report_base():
    return {
        "repository": {
            "owner": "OctoCat",
            "repo": "Hello-World",
            "url": "https://github.com/OctoCat/Hello-World",
            "source_api_url": "https://api.github.com/repos/OctoCat/Hello-World",
            "default_branch": "main",
            "archived": False,
            "disabled": False,
            "pushed_at": "2024-01-01T00:00:00Z",
            "open_issues_count": 5,
            "license": {"name": "MIT License", "spdx_id": "MIT"},
        },
        "readme": {
            "present": True,
            "source_api_url": "https://api.github.com/repos/OctoCat/Hello-World/readme",
        },
        "languages": {
            "available": True,
            "source_api_url": "https://api.github.com/repos/OctoCat/Hello-World/languages",
            "bytes_by_language": {"Python": 100},
        },
        "activity": {
            "commits": {"status": "ok", "source_api_url": "https://api.github.com/repos/OctoCat/Hello-World/commits?per_page=30", "items": [{"sha": "1"}]},
            "issues": {"status": "ok", "source_api_url": "https://api.github.com/repos/OctoCat/Hello-World/issues?per_page=30&state=all", "counts": {"open": 2, "closed": 3}, "open": [], "closed": []},
            "pull_requests": {"status": "ok", "source_api_url": "https://api.github.com/repos/OctoCat/Hello-World/pulls?per_page=30&state=all", "counts": {"open": 1, "closed": 4}, "open": [], "closed": []},
            "releases": {"status": "ok", "source_api_url": "https://api.github.com/repos/OctoCat/Hello-World/releases?per_page=30", "items": []},
            "tags": {"status": "ok", "source_api_url": "https://api.github.com/repos/OctoCat/Hello-World/tags?per_page=30", "items": [{"name": "v1"}]},
            "contributors": {"status": "ok", "source_api_url": "https://api.github.com/repos/OctoCat/Hello-World/contributors?per_page=30&anon=1", "items": [{"login": "a"}]},
        },
        "forks": {
            "status": "ok",
            "source_api_url": "https://api.github.com/repos/OctoCat/Hello-World/forks?per_page=30&sort=newest",
            "truncated": False,
            "items": [{"full_name": "x/y"}],
        },
    }


def _by_id(result):
    return {item["field_id"]: item for item in result["comparisons"]}


def test_compare_same_repo_reports_changed_unchanged_and_not_recorded():
    left = _snapshot(sid=1, report=_report_base())
    right_report = _report_base()
    right_report["repository"]["pushed_at"] = "2024-02-01T00:00:00Z"  # changed
    right_report["repository"]["open_issues_count"] = 7                # changed
    del right_report["languages"]                                      # not recorded on right
    right_report["activity"]["commits"] = {
        "status": "unavailable",
        "reason": "github_timeout",
        "source_api_url": "https://api.github.com/repos/OctoCat/Hello-World/commits?per_page=30",
    }  # changed (ok -> unavailable), but still recorded evidence
    right = _snapshot(sid=2, report=right_report)

    result = compare_snapshots(left, right)
    rows = _by_id(result)

    assert result["repository"]["identity"] == "octocat/hello-world"
    assert rows["repository.archived"]["status"] == "unchanged"
    assert rows["repository.pushed_at"]["status"] == "changed"
    assert rows["repository.pushed_at"]["left"]["value"] == "2024-01-01T00:00:00Z"
    assert rows["repository.pushed_at"]["right"]["value"] == "2024-02-01T00:00:00Z"
    assert rows["repository.open_issues_count"]["status"] == "changed"
    assert rows["languages.available"]["status"] == "not_recorded"
    assert rows["languages.available"]["left"]["state"] == "recorded"
    assert rows["languages.available"]["right"]["state"] == "not_recorded"
    assert rows["languages.available"]["right"]["reason"] == "missing_section"
    assert rows["activity.commits"]["status"] == "changed"
    assert rows["activity.commits"]["right"]["value"]["status"] == "unavailable"
    assert rows["activity.commits"]["right"]["value"]["reason"] == "github_timeout"

    summary = result["summary"]
    assert summary["total_fields"] == len(result["comparisons"])
    assert summary["changed"] + summary["unchanged"] + summary["not_recorded"] == summary["total_fields"]


def test_compare_preserves_evidence_refs_for_recorded_values():
    left = _snapshot(sid=1, report=_report_base())
    right = _snapshot(sid=2, report=_report_base())
    rows = _by_id(compare_snapshots(left, right))

    pushed = rows["repository.pushed_at"]["left"]["evidence_refs"]
    assert pushed == [{
        "field_path": "repository.pushed_at",
        "source_api_url": "https://api.github.com/repos/OctoCat/Hello-World",
    }]

    commits = rows["activity.commits"]["left"]["evidence_refs"]
    assert {
        "field_path": "activity.commits.status",
        "source_api_url": "https://api.github.com/repos/OctoCat/Hello-World/commits?per_page=30",
    } in commits
    assert {
        "field_path": "activity.commits.items",
        "source_api_url": "https://api.github.com/repos/OctoCat/Hello-World/commits?per_page=30",
    } in commits

    issues = rows["activity.issues"]["left"]["evidence_refs"]
    issue_paths = {r["field_path"] for r in issues}
    assert "activity.issues.status" in issue_paths
    assert "activity.issues.counts.open" in issue_paths
    assert "activity.issues.counts.closed" in issue_paths


def test_compare_missing_vs_recorded_evidence_is_not_recorded_not_changed():
    left_report = _report_base()
    right_report = _report_base()
    left_report["readme"]["present"] = False
    left_report["readme"]["reason"] = "not_found"
    del right_report["readme"]  # missing evidence on right side

    rows = _by_id(compare_snapshots(_snapshot(sid=1, report=left_report), _snapshot(sid=2, report=right_report)))
    readme = rows["readme.present"]
    assert readme["status"] == "not_recorded"
    assert readme["left"]["state"] == "recorded"
    assert readme["left"]["value"]["present"] is False
    assert readme["left"]["value"]["reason"] == "not_found"
    assert readme["right"]["state"] == "not_recorded"
    assert readme["right"]["reason"] == "missing_section"


def test_compare_is_deterministic_for_same_inputs():
    left = _snapshot(sid=1, report=_report_base())
    right = _snapshot(sid=2, report=_report_base())
    first = compare_snapshots(left, right)
    second = compare_snapshots(left, right)
    assert first == second
    assert [r["field_id"] for r in first["comparisons"]] == [r["field_id"] for r in second["comparisons"]]


def test_compare_rejects_different_repositories():
    left = _snapshot(sid=1, owner="OctoCat", repo="Hello-World", report=_report_base())
    right = _snapshot(sid=2, owner="SomeoneElse", repo="Other", url="https://github.com/SomeoneElse/Other", report=_report_base())
    try:
        compare_snapshots(left, right)
    except ValueError as err:
        assert "same repository" in str(err).lower()
    else:
        raise AssertionError("expected ValueError")


def test_compare_normalizes_repo_identity_case_insensitively():
    left = _snapshot(sid=1, owner="OctoCat", repo="Hello-World", report=_report_base())
    right = _snapshot(sid=2, owner="octocat", repo="hello-world", url="https://github.com/octocat/hello-world", report=_report_base())
    result = compare_snapshots(left, right)
    assert result["repository"]["identity"] == "octocat/hello-world"


def test_compare_handles_malformed_section_shapes_as_not_recorded():
    left_report = _report_base()
    right_report = _report_base()
    left_report["activity"]["issues"] = {"status": "ok", "counts": {"open": 1}}  # missing closed
    right_report["forks"] = ["bad"]
    rows = _by_id(compare_snapshots(_snapshot(sid=1, report=left_report), _snapshot(sid=2, report=right_report)))
    assert rows["activity.issues"]["left"]["state"] == "not_recorded"
    assert rows["forks"]["right"]["state"] == "not_recorded"
