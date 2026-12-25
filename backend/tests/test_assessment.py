"""Unit tests for deterministic, evidence-backed qualitative assessment."""

import copy
import json

import pytest

from app.services.assessment import INDICATOR_ORDER, REASON_LIMITATIONS, _newest_timestamp, build_assessment

BASE = "https://api.github.com/repos/psf/requests"
FULL_INDICATOR_ORDER = [
    "archived_status",
    "disabled_status",
    "reported_push_timestamp",
    "committed_at_newest",
    "authored_at_newest",
    "release_count",
    "release_published_at_newest",
    "tag_count",
    "issue_open_count",
    "issue_closed_count",
    "issue_updated_at_newest",
    "pr_open_count",
    "pr_closed_count",
    "pr_merged_at_newest",
    "contributor_count",
    "contributor_max_contributions",
    "readme_present",
    "license_metadata",
]
EXPECTED_ASSUMPTION_IDS = [
    "A1_maintainer_intent_unknown",
    "A2_bounded_observation",
    "A3_off_github_activity",
    "A4_timestamp_semantics",
    "A5_revival_outcome_unknown",
]


SECTION_URLS = {
    "commits": f"{BASE}/commits",
    "issues": f"{BASE}/issues",
    "pull_requests": f"{BASE}/pulls",
    "contributors": f"{BASE}/contributors",
    "releases": f"{BASE}/releases",
    "tags": f"{BASE}/tags",
}


def _section(name, **overrides):
    section = {
        "source_api_url": SECTION_URLS[name],
        "collected_at": "2024-01-01T00:00:00+00:00",
        "status": "ok",
        "pages_fetched": 1,
        "truncated": False,
    }
    if name in {"issues", "pull_requests"}:
        section.update({"open": [], "closed": [], "counts": {"open": 0, "closed": 0}})
    else:
        section["items"] = []
    section.update(overrides)
    return section


def full_evidence():
    """A complete, schema-faithful evidence document producing all 18 indicators."""
    commits = _section(
        "commits",
        items=[
            {
                "sha": "aaa", "message": "Older",
                "committed_at": "2023-01-01T00:00:00Z",
                "authored_at": "2022-12-31T00:00:00Z",
            },
            {
                "sha": "bbb", "message": "Newer",
                "committed_at": "2024-03-01T00:00:00Z",
                "authored_at": "2024-02-01T00:00:00Z",
            },
        ],
    )
    issues = _section(
        "issues",
        open=[{"updated_at": "2024-02-10T00:00:00Z"}],
        closed=[{"updated_at": "2024-01-10T00:00:00Z"}],
        counts={"open": 2, "closed": 5},
    )
    pulls = _section(
        "pull_requests",
        open=[{"merged_at": None}],
        closed=[{"merged_at": "2024-02-20T00:00:00Z"}],
        counts={"open": 1, "closed": 3},
    )
    contributors = _section(
        "contributors",
        items=[{"login": "ada", "contributions": 4}, {"login": "bob", "contributions": 12}],
    )
    releases = _section(
        "releases",
        items=[
            {"tag_name": "v1.0", "created_at": "2023-01-01T00:00:00Z", "published_at": "2023-01-02T00:00:00Z"},
            {"tag_name": "v2.0", "created_at": "2024-05-01T00:00:00Z", "published_at": "2024-04-01T00:00:00Z"},
        ],
    )
    tags = _section("tags", items=[{"name": "v2.0", "commit_sha": "bbb"}])

    repo_source = f"{BASE}"
    core_sources = [repo_source, f"{BASE}/readme", f"{BASE}/languages"]
    activity_sources = [
        f"{BASE}/rate_limit",
        f"{BASE}/commits",
        f"{BASE}/issues",
        f"{BASE}/pulls",
        f"{BASE}/contributors",
        f"{BASE}/releases",
        f"{BASE}/tags",
    ]
    return {
        "repository": {
            "owner": "psf", "repo": "requests", "url": "https://github.com/psf/requests",
            "source_api_url": repo_source, "collected_at": "2024-05-01T00:00:00+00:00",
            "description": "HTTP for Humans", "default_branch": "main", "language": "Python",
            "license": {"name": "Apache License 2.0", "spdx_id": "Apache-2.0"},
            "stars": 50000, "forks": 8000, "watchers": 2000, "open_issues_count": 100,
            "created_at": "2011-01-01T00:00:00Z", "updated_at": "2024-05-01T00:00:00Z",
            "pushed_at": "2024-04-01T00:00:00Z", "archived": False, "disabled": False,
            "fork": False, "homepage": None, "topics": ["http"],
        },
        "readme": {
            "present": True, "source_api_url": f"{BASE}/readme",
            "collected_at": "2024-05-01T00:00:00+00:00",
            "html_url": "https://github.com/psf/requests#readme",
            "content": "SECRET_README_CONTENT_NOT_FOR_DUPLICATION",
        },
        "languages": {
            "available": True, "source_api_url": f"{BASE}/languages",
            "collected_at": "2024-05-01T00:00:00+00:00",
            "bytes_by_language": {"Python": 1234567},
        },
        "activity": {
            "rate_limit_snapshot": {
                "source_api_url": f"{BASE}/rate_limit",
                "collected_at": "2024-05-01T00:00:00+00:00",
                "status": "ok", "pages_fetched": 0, "truncated": False,
                "core": {"limit": 5000, "remaining": 4990, "reset": 1700000000},
            },
            "commits": commits,
            "issues": issues,
            "pull_requests": pulls,
            "contributors": contributors,
            "releases": releases,
            "tags": tags,
        },
        "sources": core_sources + activity_sources,
        "partial": False,
        "unavailable_sections": [],
        "note": "Raw observable GitHub data only. No analysis, findings, or claims about why work stopped.",
    }


def assessment_for(evidence):
    return build_assessment(evidence)


def indicator(assessment, indicator_id):
    return next((item for item in assessment["indicators"] if item["id"] == indicator_id), None)


def limitation(assessment, limitation_id):
    return next((item for item in assessment["limitations"] if item["id"] == limitation_id), None)


def _has_path(evidence, field_path):
    """Independent field-path check (does not reuse the module under test)."""
    nodes = [evidence]
    for part in field_path.split("."):
        next_nodes = []
        for node in nodes:
            if part.endswith("[]"):
                key = part[:-2]
                if isinstance(node, dict) and isinstance(node.get(key), list):
                    next_nodes.append(node[key])
            elif isinstance(node, dict) and part in node:
                next_nodes.append(node[part])
            elif isinstance(node, list):
                for item in node:
                    if isinstance(item, dict) and part in item:
                        next_nodes.append(item[part])
        nodes = [n for n in next_nodes if n is not None]
        if not nodes:
            return False
    return True


# --- Ordering, determinism, evidence references ---


def test_exact_indicator_order_matches_fixed_catalogue():
    result = assessment_for(full_evidence())
    ids = [item["id"] for item in result["indicators"]]

    assert ids == FULL_INDICATOR_ORDER
    assert list(INDICATOR_ORDER) == FULL_INDICATOR_ORDER
    assert result["summary"]["indicator_ids"] == FULL_INDICATOR_ORDER


def test_indicator_order_is_stable_for_subsets():
    evidence = full_evidence()
    evidence["readme"] = {"present": False, "source_api_url": f"{BASE}/readme", "reason": "not_found"}
    evidence["repository"]["license"] = None
    ids = [item["id"] for item in assessment_for(evidence)["indicators"]]

    assert "readme_present" not in ids
    assert "license_metadata" not in ids
    assert ids == [key for key in INDICATOR_ORDER if key in ids]


def test_assessment_is_deterministic_and_does_not_mutate_evidence():
    evidence = full_evidence()
    before = copy.deepcopy(evidence)

    first = assessment_for(evidence)
    second = assessment_for(evidence)

    assert first == second
    assert evidence == before


def test_every_evidence_ref_points_to_real_field_and_genuine_source_url():
    evidence = full_evidence()
    result = assessment_for(evidence)
    genuine_urls = set(evidence["sources"])
    seen_refs = 0

    for group in ("facts", "indicators", "limitations"):
        for item in result[group]:
            for ref in item["evidence_refs"]:
                seen_refs += 1
                assert set(ref) == {"field_path", "source_api_url"}
                assert _has_path(evidence, ref["field_path"]), ref["field_path"]
                assert ref["source_api_url"] in genuine_urls, ref["source_api_url"]

    assert seen_refs > 30


def test_assumptions_are_fixed_and_cite_no_evidence():
    result = assessment_for(full_evidence())
    assert [item["id"] for item in result["assumptions"]] == EXPECTED_ASSUMPTION_IDS
    for item in result["assumptions"]:
        assert set(item) == {"id", "statement", "uncertainty"}
        assert "evidence_refs" not in item


# --- Refinement 1: independent committed_at / authored_at ---


def test_commit_timestamps_are_reported_independently():
    result = assessment_for(full_evidence())
    committed = indicator(result, "committed_at_newest")
    authored = indicator(result, "authored_at_newest")

    assert committed["statement"] == "Newest observed commit `committed_at` is 2024-03-01T00:00:00Z."
    assert authored["statement"] == "Newest observed commit `authored_at` is 2024-02-01T00:00:00Z."
    assert committed["evidence_refs"] == [
        {"field_path": "activity.commits.items[].committed_at", "source_api_url": f"{BASE}/commits"}
    ]
    assert authored["evidence_refs"] == [
        {"field_path": "activity.commits.items[].authored_at", "source_api_url": f"{BASE}/commits"}
    ]
    assert "not interchangeable" in " ".join(committed["limitations"])
    assert "not interchangeable" in " ".join(authored["limitations"])
    assert "2024-02-01T00:00:00Z" not in committed["statement"]
    assert "2024-03-01T00:00:00Z" not in authored["statement"]


def test_commit_timestamp_indicators_fire_independently_when_one_field_is_missing():
    evidence = full_evidence()
    evidence["activity"]["commits"]["items"] = [
        {"sha": "aaa", "committed_at": "2024-03-01T00:00:00Z", "authored_at": None}
    ]
    ids = [item["id"] for item in assessment_for(evidence)["indicators"]]

    assert "committed_at_newest" in ids
    assert "authored_at_newest" not in ids


# --- Refinement 2: strict count validation ---


@pytest.mark.parametrize("invalid_count", [None, "2", -1, True, 1.5])
@pytest.mark.parametrize("section", ["issues", "pull_requests"])
def test_invalid_counts_emit_limitation_not_zero(section, invalid_count):
    evidence = full_evidence()
    evidence["activity"][section]["counts"]["open"] = invalid_count
    result = assessment_for(evidence)
    prefix = "issue" if section == "issues" else "pr"

    assert indicator(result, f"{prefix}_open_count") is None
    assert indicator(result, f"{prefix}_closed_count") is not None
    entry = limitation(result, f"{section}_invalid_open_count")
    assert entry is not None
    assert "no zero was substituted" in entry["statement"]
    assert entry["evidence_refs"] == [
        {"field_path": f"activity.{section}.counts", "source_api_url": SECTION_URLS[section]}
    ]


@pytest.mark.parametrize("section", ["issues", "pull_requests"])
def test_missing_counts_object_emits_neutral_limitations(section):
    evidence = full_evidence()
    del evidence["activity"][section]["counts"]
    result = assessment_for(evidence)
    prefix = "issue" if section == "issues" else "pr"

    assert indicator(result, f"{prefix}_open_count") is None
    assert indicator(result, f"{prefix}_closed_count") is None
    assert limitation(result, f"{section}_invalid_open_count") is not None
    assert limitation(result, f"{section}_invalid_closed_count") is not None


def test_zero_is_a_valid_count_when_actually_reported():
    evidence = full_evidence()
    evidence["activity"]["issues"]["counts"]["open"] = 0
    result = assessment_for(evidence)

    assert indicator(result, "issue_open_count")["statement"] == "Observed issue `counts.open` is 0."


# --- Refinement 4: exact evidence references per claim ---


def test_release_count_and_published_at_have_distinct_exact_refs():
    result = assessment_for(full_evidence())
    count = indicator(result, "release_count")
    published = indicator(result, "release_published_at_newest")

    assert count["statement"] == "2 release record(s) were observed."
    assert count["evidence_refs"] == [
        {"field_path": "activity.releases.items", "source_api_url": f"{BASE}/releases"}
    ]
    assert published["statement"] == "Newest observed release `published_at` is 2024-04-01T00:00:00Z."
    assert published["evidence_refs"] == [
        {"field_path": "activity.releases.items[].published_at", "source_api_url": f"{BASE}/releases"}
    ]
    # created_at (2024-05-01) must not be substituted for published_at (2024-04-01).
    assert "2024-05-01" not in published["statement"]


def test_release_without_published_at_emits_only_count():
    evidence = full_evidence()
    for item in evidence["activity"]["releases"]["items"]:
        item["published_at"] = None
    ids = [item["id"] for item in assessment_for(evidence)["indicators"]]

    assert "release_count" in ids
    assert "release_published_at_newest" not in ids


def test_tag_count_has_no_recency_indicator_and_states_limitation():
    result = assessment_for(full_evidence())
    assert indicator(result, "tag_count")["statement"] == "1 tag record(s) were observed."
    assert limitation(result, "tags_have_no_timestamps") is not None
    assert not any("tag" in item["id"] and "newest" in item["id"] for item in result["indicators"])


def test_issue_and_pr_timestamp_refs_cite_only_contributing_arrays():
    evidence = full_evidence()
    evidence["activity"]["issues"]["open"] = []
    evidence["activity"]["pull_requests"]["open"] = []
    result = assessment_for(evidence)

    assert indicator(result, "issue_updated_at_newest")["evidence_refs"] == [
        {"field_path": "activity.issues.closed[].updated_at", "source_api_url": SECTION_URLS["issues"]}
    ]
    assert indicator(result, "pr_merged_at_newest")["evidence_refs"] == [
        {"field_path": "activity.pull_requests.closed[].merged_at", "source_api_url": SECTION_URLS["pull_requests"]}
    ]


# --- Refinement 3: concise facts ---


def test_facts_summarize_fields_without_duplicating_raw_structures():
    evidence = full_evidence()
    result = assessment_for(evidence)
    fact_ids = [item["id"] for item in result["facts"]]

    assert fact_ids == [
        "repository_state", "repository_timestamps", "repository_metadata",
        "documentation", "activity_section_metadata", "rate_limit_snapshot",
    ]
    payload = json.dumps(result["facts"])
    assert "SECRET_README_CONTENT_NOT_FOR_DUPLICATION" not in payload
    assert "1234567" not in payload
    assert "HTTP for Humans" not in payload
    assert "SECRET_README_CONTENT_NOT_FOR_DUPLICATION" in json.dumps(evidence)
    for item in result["facts"]:
        assert len(item["statement"]) < 220


# --- Incomplete evidence and limitations ---


def test_activity_categories_are_interpreted_independently():
    evidence = full_evidence()
    evidence["activity"]["commits"] = _section(
        "commits", status="unavailable", reason="github_unavailable", items=[]
    )
    result = assessment_for(evidence)
    ids = {item["id"] for item in result["indicators"]}

    assert "committed_at_newest" not in ids
    assert "authored_at_newest" not in ids
    assert "reported_push_timestamp" in ids
    assert "release_count" in ids
    assert "tag_count" in ids
    assert "issue_open_count" in ids
    assert "pr_open_count" in ids
    assert "contributor_count" in ids
    assert limitation(result, "commits_unavailable") is not None


def test_computing_contributors_emits_limitation_only():
    evidence = full_evidence()
    evidence["activity"]["contributors"] = _section(
        "contributors", status="unavailable", reason="computing", items=[]
    )
    result = assessment_for(evidence)
    ids = {item["id"] for item in result["indicators"]}

    assert "contributor_count" not in ids
    assert "contributor_max_contributions" not in ids
    assert limitation(result, "contributors_unavailable")["statement"] == REASON_LIMITATIONS["computing"]


@pytest.mark.parametrize("reason", list(REASON_LIMITATIONS))
def test_unavailable_reasons_emit_neutral_static_limitations(reason):
    evidence = full_evidence()
    evidence["activity"]["contributors"] = _section(
        "contributors", status="unavailable", reason=reason, items=[]
    )
    result = assessment_for(evidence)

    assert limitation(result, "contributors_unavailable")["statement"] == REASON_LIMITATIONS[reason]
    assert "abandoned" not in json.dumps(result).lower()
    assert "maintainers stopped" not in json.dumps(result).lower()


def test_truncated_sections_produce_limitations_and_indicator_caveats():
    evidence = full_evidence()
    for name in ("commits", "issues", "pull_requests", "contributors", "releases", "tags"):
        evidence["activity"][name]["truncated"] = True
        evidence["activity"][name]["pages_fetched"] = 2
    result = assessment_for(evidence)

    for name in ("commits", "issues", "pull_requests", "contributors", "releases", "tags"):
        entry = limitation(result, f"{name}_truncated")
        assert entry is not None
        assert "observed items only" in entry["statement"]
        assert entry["evidence_refs"][0]["field_path"] == f"activity.{name}.truncated"
    for item in result["indicators"]:
        if item["id"] in ("committed_at_newest", "release_count", "issue_open_count", "tag_count"):
            assert any("truncated" in text.lower() for text in item["limitations"])


def test_partial_investigation_limitation_lists_unavailable_sections():
    evidence = full_evidence()
    evidence["partial"] = True
    evidence["unavailable_sections"] = ["languages", "activity.commits"]
    result = assessment_for(evidence)

    entry = limitation(result, "partial_investigation")
    assert "languages" in entry["statement"]
    assert "activity.commits" in entry["statement"]
    assert "No negative conclusion" in entry["statement"]


def test_empty_activity_observations_emit_only_zero_observation_indicators():
    evidence = full_evidence()
    for field in ("archived", "disabled", "pushed_at", "license"):
        evidence["repository"][field] = None
    evidence["readme"] = {
        "present": False, "source_api_url": f"{BASE}/readme", "reason": "not_found",
        "collected_at": "2024-05-01T00:00:00+00:00",
    }
    evidence["languages"] = {
        "available": False, "source_api_url": f"{BASE}/languages", "reason": "not_found",
        "collected_at": "2024-05-01T00:00:00+00:00",
    }
    for name in ("commits", "issues", "pull_requests", "contributors", "releases", "tags"):
        section = evidence["activity"][name]
        if "items" in section:
            section["items"] = []
        else:
            section["open"] = []
            section["closed"] = []
            section["counts"] = {"open": 0, "closed": 0}
    result = assessment_for(evidence)
    ids = {item["id"] for item in result["indicators"]}

    assert ids == {
        "release_count", "tag_count", "issue_open_count", "issue_closed_count",
        "pr_open_count", "pr_closed_count", "contributor_count",
    }
    assert result["summary"]["indicator_ids"] == [item["id"] for item in result["indicators"]]
    assert limitation(result, "empty_activity_observations") is not None
    assert "not evidence that work stopped" in limitation(result, "empty_activity_observations")["statement"]
    assert limitation(result, "readme_unavailable")["statement"] == REASON_LIMITATIONS["not_found"]
    assert limitation(result, "languages_unavailable")["statement"] == REASON_LIMITATIONS["not_found"]
    assert limitation(result, "insufficient_evidence_for_indicators") is None


def test_all_sections_unavailable_and_absent_core_yields_no_indicators():
    evidence = full_evidence()
    for field in ("archived", "disabled", "pushed_at", "license"):
        evidence["repository"][field] = None
    evidence["readme"] = {
        "present": False, "source_api_url": f"{BASE}/readme", "reason": "not_found",
        "collected_at": "2024-05-01T00:00:00+00:00",
    }
    for name in ("commits", "issues", "pull_requests", "contributors", "releases", "tags"):
        evidence["activity"][name] = _section(
            name,
            status="unavailable",
            reason="github_unavailable",
            items=[],
            open=[],
            closed=[],
            counts={},
        )
    result = assessment_for(evidence)

    assert result["indicators"] == []
    assert result["summary"]["indicator_ids"] == []
    assert "No indicators could be formed" in result["summary"]["statement"]
    assert limitation(result, "insufficient_evidence_for_indicators") is not None
    assert len(result["limitations"]) >= 8


def test_unavailable_rate_limit_snapshot_does_not_break_indicators():
    evidence = full_evidence()
    evidence["activity"]["rate_limit_snapshot"] = {
        "source_api_url": f"{BASE}/rate_limit",
        "collected_at": "2024-05-01T00:00:00+00:00",
        "status": "unavailable", "reason": "github_unavailable",
        "pages_fetched": 0, "truncated": False, "core": {},
    }
    result = assessment_for(evidence)

    assert len(result["indicators"]) == len(FULL_INDICATOR_ORDER)
    assert limitation(result, "rate_limit_snapshot_unavailable") is not None


def test_readme_and_license_absence_emits_limitation_not_negative_claim():
    evidence = full_evidence()
    evidence["readme"] = {
        "present": False, "source_api_url": f"{BASE}/readme", "reason": "not_found",
        "collected_at": "2024-05-01T00:00:00+00:00",
    }
    evidence["repository"]["license"] = None
    result = assessment_for(evidence)
    ids = {item["id"] for item in result["indicators"]}

    assert "readme_present" not in ids
    assert "license_metadata" not in ids
    assert limitation(result, "repository_license_absent") is not None
    assert "no conclusion is drawn" in limitation(result, "repository_license_absent")["statement"]


# --- No scores or verdicts ---


def test_summary_and_assessment_have_no_score_category_or_verdict():
    result = assessment_for(full_evidence())
    assert set(result) == {
        "collected_at", "facts", "indicators", "assumptions", "limitations", "summary",
    }
    assert result["collected_at"] == "2024-05-01T00:00:00+00:00"
    assert set(result["summary"]) == {"statement", "indicator_ids"}

    payload = json.dumps(result).lower()
    for forbidden_key in ("score", "verdict", "revival_probability", "health_category", "recommendation"):
        assert forbidden_key not in payload
    for forbidden_phrase in ("is abandoned", "work stopped", "worth reviving", "should be revived", "stale project"):
        assert forbidden_phrase not in payload


# --- Review fixes: incomplete evidence limitations and timezone-aware ordering ---


@pytest.mark.parametrize("field, value, indicator_id, limitation_id", [
    ("pushed_at", "", "reported_push_timestamp", "repository_pushed_at_absent"),
    ("pushed_at", "   ", "reported_push_timestamp", "repository_pushed_at_absent"),
    ("license", {}, "license_metadata", "repository_license_absent"),
    ("license", {"name": "", "spdx_id": None}, "license_metadata", "repository_license_absent"),
    ("archived", "", "archived_status", "repository_archived_absent"),
    ("disabled", 0, "disabled_status", "repository_disabled_absent"),
])
def test_invalid_repository_values_emit_limitation_not_indicator(field, value, indicator_id, limitation_id):
    evidence = full_evidence()
    evidence["repository"][field] = value
    result = assessment_for(evidence)
    ids = {item["id"] for item in result["indicators"]}

    assert indicator_id not in ids
    assert limitation(result, limitation_id) is not None
    assert "no conclusion is drawn" in limitation(result, limitation_id)["statement"]
    if field == "license":
        metadata_refs = next(f for f in result["facts"] if f["id"] == "repository_metadata")["evidence_refs"]
        assert all(ref["field_path"] != "repository.license" for ref in metadata_refs)


@pytest.mark.parametrize("section, present_key, indicator_id", [
    ("readme", "present", "readme_present"),
    ("languages", "available", None),
])
@pytest.mark.parametrize("value", [None, "", 1])
def test_unknown_availability_emits_neutral_limitation(section, present_key, indicator_id, value):
    evidence = full_evidence()
    evidence[section][present_key] = value
    result = assessment_for(evidence)
    ids = {item["id"] for item in result["indicators"]}

    if indicator_id is not None:
        assert indicator_id not in ids
    entry = limitation(result, f"{section}_unavailable")
    assert entry is not None
    assert "no conclusion is drawn" in entry["statement"]
    assert all(_has_path(evidence, ref["field_path"]) for ref in entry["evidence_refs"])


def test_evidence_refs_remain_valid_for_incomplete_evidence():
    evidence = full_evidence()
    evidence["repository"]["archived"] = ""
    evidence["repository"]["disabled"] = 0
    evidence["repository"]["pushed_at"] = "   "
    evidence["repository"]["license"] = {}
    evidence["readme"]["present"] = None
    evidence["languages"]["available"] = None
    result = assessment_for(evidence)
    genuine_urls = set(evidence["sources"])

    for group in ("facts", "indicators", "limitations"):
        for item in result[group]:
            for ref in item["evidence_refs"]:
                assert _has_path(evidence, ref["field_path"]), ref["field_path"]
                assert ref["source_api_url"] in genuine_urls

    for fact_id in ("repository_state", "repository_timestamps", "repository_metadata"):
        fact = next(item for item in result["facts"] if item["id"] == fact_id)
        for field_path in ("repository.archived", "repository.disabled", "repository.pushed_at", "repository.license"):
            assert all(ref["field_path"] != field_path for ref in fact["evidence_refs"])


def test_invalid_repo_fields_are_excluded_from_facts_but_valid_siblings_remain():
    evidence = full_evidence()
    evidence["repository"]["archived"] = "false"
    evidence["repository"]["disabled"] = 0
    evidence["repository"]["pushed_at"] = "   "
    result = assessment_for(evidence)

    state = next(item for item in result["facts"] if item["id"] == "repository_state")
    timestamps = next(item for item in result["facts"] if item["id"] == "repository_timestamps")

    assert [ref["field_path"] for ref in state["evidence_refs"]] == ["repository.fork"]
    assert "`fork`" in state["statement"]
    assert "`archived`" not in state["statement"]
    assert "`disabled`" not in state["statement"]

    assert [ref["field_path"] for ref in timestamps["evidence_refs"]] == [
        "repository.created_at",
        "repository.updated_at",
    ]
    assert "`created_at`" in timestamps["statement"]
    assert "`updated_at`" in timestamps["statement"]
    assert "`pushed_at`" not in timestamps["statement"]

    assert limitation(result, "repository_archived_absent") is not None
    assert limitation(result, "repository_disabled_absent") is not None
    assert limitation(result, "repository_pushed_at_absent") is not None

    for group in ("facts", "indicators", "limitations"):
        for item in result[group]:
            for ref in item["evidence_refs"]:
                assert _has_path(evidence, ref["field_path"])
                assert ref["source_api_url"] in set(evidence["sources"])


@pytest.mark.parametrize("field, indicator_id", [
    ("committed_at", "committed_at_newest"),
    ("authored_at", "authored_at_newest"),
])
def test_newest_timestamp_mixed_timezone_offsets(field, indicator_id):
    evidence = full_evidence()
    evidence["activity"]["commits"]["items"] = [
        {"sha": "a", field: "2024-03-01T01:00:00+02:00"},
        {"sha": "b", field: "2024-03-01T00:00:00Z"},
    ]
    result = assessment_for(evidence)
    item = indicator(result, indicator_id)

    assert item["statement"] == f"Newest observed commit `{field}` is 2024-03-01T00:00:00Z."
    assert "chronological instant" in " ".join(item["limitations"])
    assert _newest_timestamp(["2024-03-01T01:00:00+02:00", "2024-03-01T00:00:00Z"]) == "2024-03-01T00:00:00Z"


def test_newest_timestamp_naive_malformed_and_tie_breaking():
    assert _newest_timestamp(["2024-03-01T00:30:00", "2024-03-01T00:15:00+00:00"]) == "2024-03-01T00:30:00"
    assert _newest_timestamp(["not-a-timestamp", "", "   ", None, 123]) is None
    # Equal instants yield a deterministic tie-break on the original string.
    assert _newest_timestamp(["2024-03-01T00:00:00+00:00", "2024-03-01T00:00:00Z"]) == "2024-03-01T00:00:00Z"


def test_malformed_commit_timestamps_emit_no_indicator_without_crashing():
    evidence = full_evidence()
    evidence["activity"]["commits"]["items"] = [
        {"sha": "a", "committed_at": "not-a-timestamp", "authored_at": "2024-03-01T00:00:00-05:00"},
        {"sha": "b", "committed_at": "   ", "authored_at": "2024-02-28T21:00:00Z"},
    ]
    result = assessment_for(evidence)
    ids = {item["id"] for item in result["indicators"]}

    assert "committed_at_newest" not in ids
    # 2024-03-01T00:00:00-05:00 == 2024-03-01T05:00:00Z, later than 2024-02-28T21:00:00Z.
    assert indicator(result, "authored_at_newest")["statement"] == (
        "Newest observed commit `authored_at` is 2024-03-01T00:00:00-05:00."
    )
