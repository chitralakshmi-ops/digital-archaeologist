"""Deterministic, qualitative interpretation of collected GitHub evidence.

This module is an additive layer over the raw evidence returned by
collector.collect_core_evidence and activity_collector.collect_activity_evidence.
It never calls GitHub, mutates evidence, assigns scores, judges abandonment, or
guesses maintainer intent. Each indicator is one claim with exact field-level
references to the evidence supporting it.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

# Fixed, stable indicator declaration and output order.
INDICATOR_ORDER: tuple[str, ...] = (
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
)

ACTIVITY_SECTIONS: tuple[str, ...] = (
    "commits",
    "issues",
    "pull_requests",
    "contributors",
    "releases",
    "tags",
)

LIST_SECTIONS: frozenset[str] = frozenset({"commits", "contributors", "releases", "tags"})

BOUNDED_LIMITATION = (
    "Based on at most 2 pages of 30 items per activity section; unobserved records may exist."
)
TIMESTAMP_ORDER_LIMITATION = (
    "Newest means the latest chronological instant parsed from ISO-8601 values of this field; "
    "naive timestamps are treated as UTC, unparseable values are ignored, and the original "
    "timestamp string is reported unchanged."
)
COMMIT_FIELD_LIMITATION = (
    "committed_at and authored_at are separate GitHub fields; they are reported independently "
    "and are not interchangeable."
)
TAGS_NO_TIMESTAMPS_LIMITATION = (
    "The GitHub tags endpoint returns no timestamps; tag recency cannot be determined and "
    "tag order is not assumed chronological."
)
ISSUE_COUNT_LIMITATION = (
    "Observed issue items only (pull requests excluded); not asserted equal to "
    "repository.open_issues_count, which is a separate GitHub-reported field."
)
PR_COUNT_LIMITATION = (
    "Observed pull request items only; no inference about review quality or merge decisions."
)

ALTERNATIVE_COMMITS = (
    "Work may occur through issues, pull requests, releases, forks, or tasks that do not "
    "produce commits in the observed branch.",
)
ALTERNATIVE_PUSH = (
    "Push metadata does not describe non-push activity such as issue discussion or release management.",
)
ALTERNATIVE_RELEASES = (
    "Release practices vary; release records alone do not establish project status or intent.",
)
ALTERNATIVE_ISSUES = (
    "Discussion, triage, or issue tracking may also occur outside GitHub.",
)
ALTERNATIVE_PRS = (
    "Contribution and review activity may also occur outside the observed pull request pages.",
)
ALTERNATIVE_CONTRIBUTORS = (
    "GitHub contribution counts are repository-specific and do not include all forms of contribution.",
)

REASON_LIMITATIONS: dict[str, str] = {
    "computing": (
        "GitHub was computing contributor statistics at collection time (HTTP 202); "
        "no contributor conclusion is drawn."
    ),
    "github_conflict": (
        "GitHub returned HTTP 409 for this section; it is treated as unavailable evidence, "
        "not as inactivity."
    ),
    "not_found": "GitHub returned HTTP 404 for this resource; no data was observed here.",
    "unexpected_response": (
        "GitHub returned a response shape the collector did not expect; no conclusion is drawn "
        "from this section."
    ),
    "invalid_response": (
        "GitHub returned malformed data for this section; no conclusion is drawn from this section."
    ),
    "github_timeout": (
        "GitHub did not respond in time for this section; no conclusion is drawn from this section."
    ),
    "github_unavailable": (
        "This section could not be read from GitHub; no conclusion is drawn from this section."
    ),
    "github_rate_limit": (
        "GitHub rate limiting prevented reading this section; no conclusion is drawn from this section."
    ),
    "unsupported_encoding": (
        "The README encoding was not supported; no conclusion is drawn from this section."
    ),
    "invalid_content": (
        "The README content could not be decoded; no conclusion is drawn from this section."
    ),
}
UNKNOWN_REASON_LIMITATION = (
    "This section was unavailable; no conclusion is drawn from this section."
)

FIXED_ASSUMPTIONS: tuple[dict[str, str], ...] = (
    {
        "id": "A1_maintainer_intent_unknown",
        "statement": (
            "Public GitHub data cannot establish why work did or did not continue, or whether "
            "maintainers intend to return."
        ),
        "uncertainty": "Intent and causes are not observable from public repository data.",
    },
    {
        "id": "A2_bounded_observation",
        "statement": (
            "Activity sections are limited to at most 2 pages of 30 items per section; "
            "unobserved records may exist."
        ),
        "uncertainty": "Only bounded, collected pages are represented in this assessment.",
    },
    {
        "id": "A3_off_github_activity",
        "statement": (
            "Development, coordination, or maintenance may occur outside this repository's "
            "public GitHub data (other branches, forks, private repositories, external trackers)."
        ),
        "uncertainty": "Public repository data does not cover off-GitHub or private work.",
    },
    {
        "id": "A4_timestamp_semantics",
        "statement": (
            "GitHub-supplied timestamps and flags do not establish authorship continuity, "
            "support status, or review quality."
        ),
        "uncertainty": "Timestamps record GitHub metadata, not human intent or project health.",
    },
    {
        "id": "A5_revival_outcome_unknown",
        "statement": (
            "Whether reviving the repository would succeed depends on factors absent from this "
            "evidence (dependencies, compatibility, community, licensing review, project goals)."
        ),
        "uncertainty": "Revival outcomes cannot be determined from the collected evidence.",
    },
)


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _path_exists(evidence: Mapping[str, Any], field_path: str) -> bool:
    """Confirm a field path exists with a non-null value before citing it.

    Empty lists and dicts are valid cited fields; only a missing key or an
    explicit null value invalidates a reference.
    """
    nodes: list[Any] = [evidence]
    parts = field_path.split(".")
    for index, part in enumerate(parts):
        is_last = index == len(parts) - 1
        collection = part.endswith("[]")
        key = part[:-2] if collection else part
        next_nodes: list[Any] = []
        for node in nodes:
            if isinstance(node, dict) and key in node:
                value = node[key]
                if value is None:
                    continue
                if collection:
                    if not isinstance(value, list):
                        continue
                    next_nodes.extend(value if not is_last else [value])
                else:
                    next_nodes.append(value)
            elif isinstance(node, list):
                next_nodes.extend(
                    item[key]
                    for item in node
                    if isinstance(item, dict) and key in item and item[key] is not None
                )
        nodes = next_nodes
        if not nodes:
            return False
    return True


def _ref(evidence: Mapping[str, Any], field_path: str, source_url: Any) -> dict[str, str] | None:
    """Build an evidence reference only for a real field and a genuine source URL."""
    if not isinstance(source_url, str) or not source_url:
        return None
    if not _path_exists(evidence, field_path):
        return None
    return {"field_path": field_path, "source_api_url": source_url}


def _refs(
    evidence: Mapping[str, Any],
    section: Mapping[str, Any],
    field_paths: tuple[str, ...],
    *,
    prefix: str = "",
) -> list[dict[str, str]]:
    url = section.get("source_api_url")
    results: list[dict[str, str]] = []
    for path in field_paths:
        full_path = f"{prefix}{path}" if prefix else path
        ref = _ref(evidence, full_path, url)
        if ref is not None:
            results.append(ref)
    return results


def _section(evidence: Mapping[str, Any], name: str) -> dict[str, Any]:
    return _dict(_dict(evidence.get("activity")).get(name))


def _valid_count(value: Any) -> bool:
    """Only non-negative integers (excluding bool) are valid observed counts."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _non_empty_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _license_paths(license_info: Mapping[str, Any]) -> tuple[str, ...]:
    return tuple(
        path for path, value in (("name", license_info.get("name")), ("spdx_id", license_info.get("spdx_id")))
        if _non_empty_string(value)
    )


def _timestamp_instant(value: str) -> datetime | None:
    """Parse an ISO-8601 string into a UTC instant; naive values are treated as UTC."""
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def _field_values(items: list[Any], field: str) -> list[Any]:
    return [
        item[field]
        for item in items
        if isinstance(item, dict) and field in item and item[field] is not None
    ]


def _newest_timestamp(values: list[Any]) -> str | None:
    """Return the original string for the latest chronological instant, deterministically."""
    candidates = [
        (instant, value)
        for value in values
        if isinstance(value, str)
        and value.strip()
        and (instant := _timestamp_instant(value)) is not None
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda item: (item[0], item[1]))[1]


def _bounded_limitations(section: Mapping[str, Any]) -> list[str]:
    limitations = [BOUNDED_LIMITATION]
    if section.get("truncated") is True:
        limitations.append(
            f"Collected pages were truncated after {section.get('pages_fetched')} page(s); "
            "counts and timestamps describe observed items only."
        )
    return limitations


def _indicator(
    indicator_id: str,
    statement: str,
    refs: list[dict[str, str]],
    limitations: list[str],
    alternatives: tuple[str, ...] = (),
) -> dict[str, Any]:
    return {
        "id": indicator_id,
        "statement": statement,
        "evidence_refs": refs,
        "limitations": list(limitations),
        "alternative_interpretations": list(alternatives),
    }


def _limitation(limitation_id: str, statement: str, refs: list[dict[str, str]]) -> dict[str, Any]:
    return {"id": limitation_id, "statement": statement, "evidence_refs": refs}


def _reason_statement(reason: Any) -> str:
    if isinstance(reason, str):
        return REASON_LIMITATIONS.get(reason, UNKNOWN_REASON_LIMITATION)
    return UNKNOWN_REASON_LIMITATION


def _cited_field_names(refs: list[dict[str, str]], prefix: str) -> str:
    cited = {ref["field_path"][len(prefix):] for ref in refs if ref["field_path"].startswith(prefix)}
    return ", ".join(f"`{name}`" for name in sorted(cited))


def _emitted_facts(evidence: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Concise, non-duplicating summaries of observed fields (no raw structures)."""
    repo = _dict(evidence.get("repository"))
    readme = _dict(evidence.get("readme"))
    languages = _dict(evidence.get("languages"))
    activity = _dict(evidence.get("activity"))
    snapshot = _dict(activity.get("rate_limit_snapshot"))
    facts: list[dict[str, Any]] = []

    state_fields = tuple(
        field for field in ("archived", "disabled", "fork")
        if field == "fork" or isinstance(repo.get(field), bool)
    )
    state_refs = _refs(evidence, repo, state_fields, prefix="repository.")
    if state_refs:
        facts.append({
            "id": "repository_state",
            "statement": "GitHub repository metadata reports state fields: "
            + _cited_field_names(state_refs, "repository.")
            + ".",
            "evidence_refs": state_refs,
        })

    timestamp_fields = ("created_at", "updated_at", "pushed_at")
    if not _non_empty_string(repo.get("pushed_at")):
        timestamp_fields = tuple(field for field in timestamp_fields if field != "pushed_at")
    timestamp_refs = _refs(evidence, repo, timestamp_fields, prefix="repository.")
    if timestamp_refs:
        facts.append({
            "id": "repository_timestamps",
            "statement": "GitHub repository metadata includes timestamp fields "
            + _cited_field_names(timestamp_refs, "repository.")
            + ".",
            "evidence_refs": timestamp_refs,
        })

    metadata_fields = (
        "default_branch", "language", "license", "stars", "forks", "watchers", "open_issues_count",
    )
    if not _license_paths(_dict(repo.get("license"))):
        metadata_fields = tuple(field for field in metadata_fields if field != "license")
    metadata_refs = _refs(evidence, repo, metadata_fields, prefix="repository.")
    if metadata_refs:
        facts.append({
            "id": "repository_metadata",
            "statement": "Observed repository metadata fields: "
            + _cited_field_names(metadata_refs, "repository.")
            + " (`open_issues_count` is GitHub-reported).",
            "evidence_refs": metadata_refs,
        })

    doc_refs = (
        _refs(evidence, readme, ("present", "reason"), prefix="readme.")
        + _refs(evidence, languages, ("available", "reason"), prefix="languages.")
    )
    if doc_refs:
        facts.append({
            "id": "documentation",
            "statement": "Evidence records README presence and language-data availability; "
            "see evidence references for status and any reason.",
            "evidence_refs": doc_refs,
        })

    activity_refs: list[dict[str, str]] = []
    for name in ACTIVITY_SECTIONS:
        section = _section(evidence, name)
        if not section:
            continue
        paths = ["status", "pages_fetched", "truncated", "reason"]
        paths.append("counts" if name in {"issues", "pull_requests"} else "items")
        activity_refs.extend(
            _refs(evidence, section, tuple(paths), prefix=f"activity.{name}.")
        )
    if activity_refs:
        facts.append({
            "id": "activity_section_metadata",
            "statement": "Activity collection recorded section status, page bounds, truncation "
            "flags, and observed count fields; see evidence references.",
            "evidence_refs": activity_refs,
        })

    core_fields = ("limit", "remaining", "reset")
    core = _dict(snapshot.get("core"))
    snapshot_refs = [
        ref
        for field in core_fields
        if (ref := _ref(evidence, f"activity.rate_limit_snapshot.core.{field}", snapshot.get("source_api_url")))
        is not None
        and _valid_count(core.get(field))
    ]
    if snapshot_refs:
        facts.append({
            "id": "rate_limit_snapshot",
            "statement": "A pre-flight rate-limit snapshot recorded integer `limit`, `remaining`, "
            "and `reset` values when available.",
            "evidence_refs": snapshot_refs,
        })

    return facts


def _emitted_indicators(evidence: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Build one-claim indicators, then emit them in fixed INDICATOR_ORDER."""
    repo = _dict(evidence.get("repository"))
    readme = _dict(evidence.get("readme"))
    commits = _section(evidence, "commits")
    issues = _section(evidence, "issues")
    pulls = _section(evidence, "pull_requests")
    contributors = _section(evidence, "contributors")
    releases = _section(evidence, "releases")
    tags = _section(evidence, "tags")
    candidates: dict[str, dict[str, Any]] = {}

    # --- Repository flags and push metadata ---
    for indicator_id, field in (("archived_status", "archived"), ("disabled_status", "disabled")):
        if isinstance(repo.get(field), bool):
            candidates[indicator_id] = _indicator(
                indicator_id,
                f"GitHub reports `{field}` as `{str(repo[field]).lower()}`.",
                _refs(evidence, repo, (field,), prefix="repository."),
                ["Reflects the current GitHub repository flag only; no cause or intent is inferred."],
            )

    if _non_empty_string(repo.get("pushed_at")):
        candidates["reported_push_timestamp"] = _indicator(
            "reported_push_timestamp",
            f"GitHub reports `pushed_at` as {repo['pushed_at']} (repository-level metadata).",
            _refs(evidence, repo, ("pushed_at",), prefix="repository."),
            [
                "Interpreted independently of the observed commit list; push metadata may reflect "
                "force pushes, branch deletions, or non-default branches.",
            ],
            ALTERNATIVE_PUSH,
        )

    # --- Commits: committed_at and authored_at are strictly independent ---
    if commits.get("status") == "ok":
        items = _list(commits.get("items"))
        commit_limitations = [COMMIT_FIELD_LIMITATION, TIMESTAMP_ORDER_LIMITATION] + _bounded_limitations(commits)
        for indicator_id, field in (("committed_at_newest", "committed_at"), ("authored_at_newest", "authored_at")):
            newest = _newest_timestamp(_field_values(items, field))
            if newest is not None:
                candidates[indicator_id] = _indicator(
                    indicator_id,
                    f"Newest observed commit `{field}` is {newest}.",
                    _refs(evidence, commits, (f"items[].{field}",), prefix="activity.commits."),
                    commit_limitations,
                    ALTERNATIVE_COMMITS,
                )

    # --- Releases: count and published_at are separate claims with separate refs ---
    if releases.get("status") == "ok":
        items = _list(releases.get("items"))
        release_limitations = _bounded_limitations(releases)
        candidates["release_count"] = _indicator(
            "release_count",
            f"{len(items)} release record(s) were observed.",
            _refs(evidence, releases, ("items",), prefix="activity.releases."),
            ["Bounded to observed release records; no claim about unobserved releases."] + release_limitations,
            ALTERNATIVE_RELEASES,
        )
        newest = _newest_timestamp(_field_values(items, "published_at"))
        if newest is not None:
            candidates["release_published_at_newest"] = _indicator(
                "release_published_at_newest",
                f"Newest observed release `published_at` is {newest}.",
                _refs(evidence, releases, ("items[].published_at",), prefix="activity.releases."),
                [
                    "Derived only from observed release records with a non-null `published_at`; "
                    "`created_at` is not substituted.",
                    TIMESTAMP_ORDER_LIMITATION,
                ] + release_limitations,
                ALTERNATIVE_RELEASES,
            )

    # --- Tags: count only; no timestamps exist in this GitHub endpoint ---
    if tags.get("status") == "ok":
        items = _list(tags.get("items"))
        candidates["tag_count"] = _indicator(
            "tag_count",
            f"{len(items)} tag record(s) were observed.",
            _refs(evidence, tags, ("items",), prefix="activity.tags."),
            [TAGS_NO_TIMESTAMPS_LIMITATION] + _bounded_limitations(tags),
            ALTERNATIVE_RELEASES,
        )

    # --- Issues: counts validated strictly; updated_at traced to exact arrays ---
    if issues.get("status") == "ok":
        counts = _dict(issues.get("counts"))
        for key, indicator_id in (("open", "issue_open_count"), ("closed", "issue_closed_count")):
            if _valid_count(counts.get(key)):
                candidates[indicator_id] = _indicator(
                    indicator_id,
                    f"Observed issue `counts.{key}` is {counts[key]}.",
                    _refs(evidence, issues, (f"counts.{key}",), prefix="activity.issues."),
                    [ISSUE_COUNT_LIMITATION] + _bounded_limitations(issues),
                    ALTERNATIVE_ISSUES,
                )
        open_values = _field_values(_list(issues.get("open")), "updated_at")
        closed_values = _field_values(_list(issues.get("closed")), "updated_at")
        updated_paths = tuple(
            path for path, values in (
                ("open[].updated_at", open_values),
                ("closed[].updated_at", closed_values),
            ) if values
        )
        newest = _newest_timestamp(open_values + closed_values)
        if newest is not None:
            candidates["issue_updated_at_newest"] = _indicator(
                "issue_updated_at_newest",
                f"Newest observed issue `updated_at` is {newest}.",
                _refs(evidence, issues, updated_paths, prefix="activity.issues."),
                [TIMESTAMP_ORDER_LIMITATION, ISSUE_COUNT_LIMITATION] + _bounded_limitations(issues),
                ALTERNATIVE_ISSUES,
            )

    # --- Pull requests: counts validated strictly; merged_at traced to exact arrays ---
    if pulls.get("status") == "ok":
        counts = _dict(pulls.get("counts"))
        for key, indicator_id in (("open", "pr_open_count"), ("closed", "pr_closed_count")):
            if _valid_count(counts.get(key)):
                candidates[indicator_id] = _indicator(
                    indicator_id,
                    f"Observed pull request `counts.{key}` is {counts[key]}.",
                    _refs(evidence, pulls, (f"counts.{key}",), prefix="activity.pull_requests."),
                    [PR_COUNT_LIMITATION] + _bounded_limitations(pulls),
                    ALTERNATIVE_PRS,
                )
        open_values = _field_values(_list(pulls.get("open")), "merged_at")
        closed_values = _field_values(_list(pulls.get("closed")), "merged_at")
        merged_paths = tuple(
            path for path, values in (
                ("open[].merged_at", open_values),
                ("closed[].merged_at", closed_values),
            ) if values
        )
        newest = _newest_timestamp(open_values + closed_values)
        if newest is not None:
            candidates["pr_merged_at_newest"] = _indicator(
                "pr_merged_at_newest",
                f"Newest observed pull request `merged_at` is {newest}.",
                _refs(evidence, pulls, merged_paths, prefix="activity.pull_requests."),
                [TIMESTAMP_ORDER_LIMITATION, PR_COUNT_LIMITATION] + _bounded_limitations(pulls),
                ALTERNATIVE_PRS,
            )

    # --- Contributors ---
    if contributors.get("status") == "ok":
        items = _list(contributors.get("items"))
        contributor_limitations = [
            "GitHub contribution counts are repository-specific and approximate."
        ] + _bounded_limitations(contributors)
        candidates["contributor_count"] = _indicator(
            "contributor_count",
            f"{len(items)} contributor record(s) were observed.",
            _refs(evidence, contributors, ("items",), prefix="activity.contributors."),
            contributor_limitations,
            ALTERNATIVE_CONTRIBUTORS,
        )
        valid_contributions = [
            item["contributions"] for item in items
            if isinstance(item, dict) and _valid_count(item.get("contributions"))
        ]
        if valid_contributions:
            candidates["contributor_max_contributions"] = _indicator(
                "contributor_max_contributions",
                f"Highest observed `contributions` value is {max(valid_contributions)}.",
                _refs(evidence, contributors, ("items[].contributions",), prefix="activity.contributors."),
                contributor_limitations,
                ALTERNATIVE_CONTRIBUTORS,
            )

    # --- Documentation and license ---
    if readme.get("present") is True:
        candidates["readme_present"] = _indicator(
            "readme_present",
            "A README was retrieved from GitHub.",
            _refs(evidence, readme, ("present",), prefix="readme."),
            ["README presence does not describe its contents, accuracy, or maintenance."],
        )
    license_info = _dict(repo.get("license"))
    license_paths = _license_paths(license_info)
    if license_paths:
        license_desc = ", ".join(
            f"`{path}`={license_info[path]}" for path in ("name", "spdx_id")
            if path in license_paths
        )
        candidates["license_metadata"] = _indicator(
            "license_metadata",
            f"GitHub metadata reports license {license_desc}.",
            _refs(evidence, repo, tuple(f"license.{path}" for path in license_paths), prefix="repository."),
            ["GitHub license metadata is not a legal determination and may be unrecognized or absent."],
        )

    return [candidates[key] for key in INDICATOR_ORDER if key in candidates]


def _emitted_limitations(evidence: Mapping[str, Any], indicator_count: int) -> list[dict[str, Any]]:
    """Neutral limitations derived from missing, truncated, unavailable, or empty evidence."""
    repo = _dict(evidence.get("repository"))
    readme = _dict(evidence.get("readme"))
    languages = _dict(evidence.get("languages"))
    activity = _dict(evidence.get("activity"))
    limitations: list[dict[str, Any]] = []

    if evidence.get("partial") is True:
        unavailable = _list(evidence.get("unavailable_sections"))
        limitations.append(_limitation(
            "partial_investigation",
            "This investigation is marked partial; some sections could not be fully collected: "
            + (", ".join(str(item) for item in unavailable) if unavailable else "see unavailable_sections")
            + ". No negative conclusion is drawn from missing sections.",
            [],
        ))

    for name, section, present_key in (
        ("readme", readme, "present"),
        ("languages", languages, "available"),
    ):
        available = section.get(present_key)
        if available is True:
            continue
        if available is False:
            statement = _reason_statement(section.get("reason"))
        else:
            statement = (
                f"Availability of `{name}` is not recorded as a boolean in the collected "
                "evidence; no conclusion is drawn from this section."
            )
        limitations.append(_limitation(
            f"{name}_unavailable",
            statement,
            _refs(evidence, section, (present_key, "reason"), prefix=f"{name}."),
        ))

    snapshot = _dict(activity.get("rate_limit_snapshot"))
    if snapshot.get("status") == "unavailable":
        limitations.append(_limitation(
            "rate_limit_snapshot_unavailable",
            _reason_statement(snapshot.get("reason")),
            _refs(evidence, snapshot, ("status", "reason"), prefix="activity.rate_limit_snapshot."),
        ))

    for name in ACTIVITY_SECTIONS:
        section = _section(evidence, name)
        if not section:
            continue
        prefix = f"activity.{name}."
        if section.get("status") == "unavailable":
            limitations.append(_limitation(
                f"{name}_unavailable",
                _reason_statement(section.get("reason")),
                _refs(evidence, section, ("status", "reason"), prefix=prefix),
            ))
        if section.get("truncated") is True:
            limitations.append(_limitation(
                f"{name}_truncated",
                f"Activity section `{name}` was truncated after {section.get('pages_fetched')} "
                "page(s); counts and timestamps describe observed items only.",
                _refs(evidence, section, ("truncated", "pages_fetched"), prefix=prefix),
            ))

    for name in ("issues", "pull_requests"):
        section = _section(evidence, name)
        if section.get("status") != "ok":
            continue
        counts = _dict(section.get("counts"))
        for key in ("open", "closed"):
            if not _valid_count(counts.get(key)):
                limitations.append(_limitation(
                    f"{name}_invalid_{key}_count",
                    f"Observed `counts.{key}` for `{name}` is missing or not a non-negative "
                    "integer; no count statement was emitted and no zero was substituted.",
                    _refs(evidence, section, ("counts",), prefix=f"activity.{name}."),
                ))

    usable_repo_fields = {
        "archived": isinstance(repo.get("archived"), bool),
        "disabled": isinstance(repo.get("disabled"), bool),
        "pushed_at": _non_empty_string(repo.get("pushed_at")),
        "license": bool(_license_paths(_dict(repo.get("license")))),
    }
    for field, usable in usable_repo_fields.items():
        if not usable:
            limitations.append(_limitation(
                f"repository_{field}_absent",
                f"Field `repository.{field}` is not present with a usable value in the collected "
                "metadata; no conclusion is drawn from its absence.",
                [],
            ))

    commits = _section(evidence, "commits")
    if commits.get("status") == "ok":
        limitations.append(_limitation(
            "commit_timestamp_fields_independent",
            COMMIT_FIELD_LIMITATION,
            _refs(evidence, commits, ("status",), prefix="activity.commits."),
        ))
    tags = _section(evidence, "tags")
    if tags.get("status") == "ok":
        limitations.append(_limitation(
            "tags_have_no_timestamps",
            TAGS_NO_TIMESTAMPS_LIMITATION,
            _refs(evidence, tags, ("status",), prefix="activity.tags."),
        ))

    all_sections_ok = all(_section(evidence, name).get("status") == "ok" for name in ACTIVITY_SECTIONS)
    observed_any = False
    for name in ACTIVITY_SECTIONS:
        section = _section(evidence, name)
        if name in LIST_SECTIONS:
            if _list(section.get("items")):
                observed_any = True
        else:
            counts = _dict(section.get("counts"))
            if any(_valid_count(counts.get(key)) and counts[key] > 0 for key in ("open", "closed")):
                observed_any = True
    if all_sections_ok and not observed_any:
        limitations.append(_limitation(
            "empty_activity_observations",
            "No activity items appeared in the collected pages; this describes the collected "
            "evidence only and is not evidence that work stopped.",
            [],
        ))

    if indicator_count == 0:
        limitations.append(_limitation(
            "insufficient_evidence_for_indicators",
            "No indicators could be formed from the collected evidence; no inference about "
            "repository status is made.",
            [],
        ))

    return limitations


def _summary(evidence: Mapping[str, Any], indicators: list[dict[str, Any]]) -> dict[str, Any]:
    """Neutral synthesis: no health category, score, verdict, or recommendation."""
    repo = _dict(evidence.get("repository"))
    parts = [
        "This qualitative assessment reports only what can be observed in the collected GitHub "
        "evidence, with verified facts, indicators, assumptions, and limitations kept separate."
    ]
    if isinstance(repo.get("archived"), bool):
        parts.append(f"GitHub reports `archived` as `{str(repo['archived']).lower()}`.")
    if indicators:
        category_labels = (
            ("commits", ("committed_at_newest", "authored_at_newest")),
            ("releases", ("release_count", "release_published_at_newest")),
            ("tags", ("tag_count",)),
            ("issues", ("issue_open_count", "issue_closed_count", "issue_updated_at_newest")),
            ("pull requests", ("pr_open_count", "pr_closed_count", "pr_merged_at_newest")),
            ("contributors", ("contributor_count", "contributor_max_contributions")),
        )
        emitted_ids = {indicator["id"] for indicator in indicators}
        categories = [label for label, ids in category_labels if any(key in emitted_ids for key in ids)]
        if categories:
            parts.append("Observed signals were formed from: " + ", ".join(categories) + ".")
    else:
        parts.append(
            "No indicators could be formed from the collected evidence; no inference about "
            "repository status is made."
        )
    parts.append(
        "All statements are bounded by the listed limitations and public-data unknowns; no "
        "judgment about project status, intent, or numerical rating is made."
    )
    return {
        "statement": " ".join(parts),
        "indicator_ids": [indicator["id"] for indicator in indicators],
    }


def build_assessment(evidence: Mapping[str, Any]) -> dict[str, Any]:
    """Return a deterministic, additive assessment derived only from collected evidence."""
    facts = _emitted_facts(evidence)
    indicators = _emitted_indicators(evidence)
    limitations = _emitted_limitations(evidence, len(indicators))
    repo = _dict(evidence.get("repository"))
    return {
        "collected_at": repo.get("collected_at"),
        "facts": facts,
        "indicators": indicators,
        "assumptions": [dict(item) for item in FIXED_ASSUMPTIONS],
        "limitations": limitations,
        "summary": _summary(evidence, indicators),
    }
