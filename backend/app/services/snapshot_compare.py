"""Deterministic comparison of two stored investigation snapshots (same repo only).

Uses only stored snapshot report payloads. No GitHub calls, no scores/verdicts.
"""

from __future__ import annotations

from typing import Any

from app.services.repo_url import parse_github_repo_url

# Fixed whitelist of observable fields supported by the existing snapshot format.
# Each spec is explicit and auditable.
COMPARISON_FIELDS: tuple[dict[str, str], ...] = (
    {"id": "repository.archived", "label": "Repository archived flag", "group": "repository"},
    {"id": "repository.disabled", "label": "Repository disabled flag", "group": "repository"},
    {"id": "repository.pushed_at", "label": "Repository pushed_at timestamp", "group": "repository"},
    {"id": "repository.default_branch", "label": "Default branch", "group": "repository"},
    {"id": "repository.open_issues_count", "label": "Open issues count (GitHub-reported)", "group": "repository"},
    {"id": "repository.license_spdx_id", "label": "License SPDX ID (GitHub metadata)", "group": "repository"},
    {"id": "readme.present", "label": "README present", "group": "documentation"},
    {"id": "languages.available", "label": "Language data available", "group": "documentation"},
    {"id": "activity.commits", "label": "Commits observation (status/count)", "group": "activity"},
    {"id": "activity.issues", "label": "Issues observation (status/open/closed counts)", "group": "activity"},
    {"id": "activity.pull_requests", "label": "Pull requests observation (status/open/closed counts)", "group": "activity"},
    {"id": "activity.releases", "label": "Releases observation (status/count)", "group": "activity"},
    {"id": "activity.tags", "label": "Tags observation (status/count)", "group": "activity"},
    {"id": "activity.contributors", "label": "Contributors observation (status/count)", "group": "activity"},
    {"id": "forks", "label": "Direct forks observation (status/count)", "group": "forks"},
)


def _is_dict(value: Any) -> bool:
    return isinstance(value, dict)


def _safe_str(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text if text else None


def _norm_repo_key(owner: Any, repo: Any, url: Any = None) -> tuple[str, str] | None:
    if isinstance(url, str) and url.strip():
        ref, err = parse_github_repo_url(url)
        if err is None and ref is not None:
            return ref.identity_key
    if isinstance(owner, str) and isinstance(repo, str) and owner.strip() and repo.strip():
        ref, err = parse_github_repo_url(f"https://github.com/{owner.strip()}/{repo.strip()}")
        if err is None and ref is not None:
            return ref.identity_key
    return None


def snapshot_repo_key(snapshot: dict[str, Any]) -> tuple[str, str] | None:
    """Normalize repository identity from snapshot metadata/report."""
    key = _norm_repo_key(snapshot.get("repo_owner"), snapshot.get("repo_name"), snapshot.get("repo_url"))
    if key is not None:
        return key
    report = snapshot.get("report") if _is_dict(snapshot.get("report")) else {}
    repo = report.get("repository") if _is_dict(report.get("repository")) else {}
    return _norm_repo_key(repo.get("owner"), repo.get("repo"), repo.get("url"))


def _ref(field_path: str, source_api_url: Any) -> dict[str, str] | None:
    if not isinstance(field_path, str) or not field_path:
        return None
    if not isinstance(source_api_url, str) or not source_api_url.strip():
        return None
    return {"field_path": field_path, "source_api_url": source_api_url}


def _recorded(value: Any, *, evidence_refs: list[dict[str, str]] | None = None, note: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"state": "recorded", "value": value}
    if evidence_refs:
        out["evidence_refs"] = evidence_refs
    if note:
        out["note"] = note
    return out


def _not_recorded(reason: str = "missing") -> dict[str, Any]:
    return {"state": "not_recorded", "reason": reason}


def _section_source(section: Any) -> str | None:
    if not _is_dict(section):
        return None
    return _safe_str(section.get("source_api_url"))


def _extract_repo_field(report: dict[str, Any], field: str) -> dict[str, Any]:
    repo = report.get("repository")
    if not _is_dict(repo):
        return _not_recorded("missing_repository")
    if field not in repo:
        return _not_recorded("missing_field")
    value = repo.get(field)
    # A present field with null is recorded as null (observable/report value), not missing evidence.
    refs = [r for r in [_ref(f"repository.{field}", repo.get("source_api_url"))] if r]
    return _recorded(value, evidence_refs=refs)


def _extract_license_spdx(report: dict[str, Any]) -> dict[str, Any]:
    repo = report.get("repository")
    if not _is_dict(repo):
        return _not_recorded("missing_repository")
    if "license" not in repo:
        return _not_recorded("missing_field")
    license_obj = repo.get("license")
    source = repo.get("source_api_url")
    if license_obj is None:
        # Explicitly recorded as no license metadata object.
        refs = [r for r in [_ref("repository.license", source)] if r]
        return _recorded(None, evidence_refs=refs, note="license metadata is null")
    if not _is_dict(license_obj):
        return _not_recorded("invalid_field")
    spdx = license_obj.get("spdx_id")
    name = license_obj.get("name")
    # Keep raw observed values; classify as recorded (including nulls inside object).
    refs = []
    for path in ("repository.license.spdx_id", "repository.license.name"):
        ref = _ref(path, source)
        if ref:
            refs.append(ref)
    return _recorded({"spdx_id": spdx, "name": name}, evidence_refs=refs)


def _extract_readme_present(report: dict[str, Any]) -> dict[str, Any]:
    readme = report.get("readme")
    if not _is_dict(readme):
        return _not_recorded("missing_section")
    source = _section_source(readme)
    # present is the observable recorded field; reason (when present) is also recorded evidence.
    if "present" not in readme:
        # If unavailable was recorded without present flag, treat as not_recorded for this specific field.
        return _not_recorded("missing_field")
    value: dict[str, Any] = {"present": readme.get("present")}
    if "reason" in readme and readme.get("reason") is not None:
        value["reason"] = readme.get("reason")
    refs = []
    for path in ("readme.present", "readme.reason"):
        if path == "readme.reason" and "reason" not in readme:
            continue
        ref = _ref(path, source)
        if ref:
            refs.append(ref)
    return _recorded(value, evidence_refs=refs)


def _extract_languages_available(report: dict[str, Any]) -> dict[str, Any]:
    languages = report.get("languages")
    if not _is_dict(languages):
        return _not_recorded("missing_section")
    source = _section_source(languages)
    if "available" not in languages:
        return _not_recorded("missing_field")
    value: dict[str, Any] = {"available": languages.get("available")}
    if "reason" in languages and languages.get("reason") is not None:
        value["reason"] = languages.get("reason")
    refs = []
    for path in ("languages.available", "languages.reason"):
        if path == "languages.reason" and "reason" not in languages:
            continue
        ref = _ref(path, source)
        if ref:
            refs.append(ref)
    return _recorded(value, evidence_refs=refs)


def _extract_activity_section(report: dict[str, Any], name: str) -> dict[str, Any]:
    activity = report.get("activity")
    if not _is_dict(activity):
        return _not_recorded("missing_activity")
    section = activity.get(name)
    if not _is_dict(section):
        return _not_recorded("missing_section")
    source = _section_source(section)
    status = section.get("status")
    if not isinstance(status, str):
        return _not_recorded("missing_field")

    value: dict[str, Any] = {"status": status}
    refs = [r for r in [_ref(f"activity.{name}.status", source)] if r]

    if status == "ok":
        if name in ("issues", "pull_requests"):
            counts = section.get("counts")
            if not _is_dict(counts) or "open" not in counts or "closed" not in counts:
                return _not_recorded("missing_field")
            value["open"] = counts.get("open")
            value["closed"] = counts.get("closed")
            for p in (f"activity.{name}.counts.open", f"activity.{name}.counts.closed"):
                ref = _ref(p, source)
                if ref:
                    refs.append(ref)
        else:
            items = section.get("items")
            if not isinstance(items, list):
                return _not_recorded("missing_field")
            value["observed_count"] = len(items)
            ref = _ref(f"activity.{name}.items", source)
            if ref:
                refs.append(ref)
    else:
        # Unavailable/error status is recorded evidence.
        if "reason" in section and section.get("reason") is not None:
            value["reason"] = section.get("reason")
            ref = _ref(f"activity.{name}.reason", source)
            if ref:
                refs.append(ref)
    return _recorded(value, evidence_refs=refs)


def _extract_forks(report: dict[str, Any]) -> dict[str, Any]:
    forks = report.get("forks")
    if not _is_dict(forks):
        return _not_recorded("missing_section")
    source = _section_source(forks)
    status = forks.get("status")
    if not isinstance(status, str):
        return _not_recorded("missing_field")
    value: dict[str, Any] = {"status": status}
    refs = [r for r in [_ref("forks.status", source)] if r]
    if status == "ok":
        items = forks.get("items")
        if not isinstance(items, list):
            return _not_recorded("missing_field")
        value["observed_count"] = len(items)
        ref = _ref("forks.items", source)
        if ref:
            refs.append(ref)
        if "truncated" in forks:
            value["truncated"] = forks.get("truncated")
            ref = _ref("forks.truncated", source)
            if ref:
                refs.append(ref)
    else:
        if "reason" in forks and forks.get("reason") is not None:
            value["reason"] = forks.get("reason")
            ref = _ref("forks.reason", source)
            if ref:
                refs.append(ref)
    return _recorded(value, evidence_refs=refs)


def _extract_field(field_id: str, report: dict[str, Any]) -> dict[str, Any]:
    if field_id == "repository.archived":
        return _extract_repo_field(report, "archived")
    if field_id == "repository.disabled":
        return _extract_repo_field(report, "disabled")
    if field_id == "repository.pushed_at":
        return _extract_repo_field(report, "pushed_at")
    if field_id == "repository.default_branch":
        return _extract_repo_field(report, "default_branch")
    if field_id == "repository.open_issues_count":
        return _extract_repo_field(report, "open_issues_count")
    if field_id == "repository.license_spdx_id":
        return _extract_license_spdx(report)
    if field_id == "readme.present":
        return _extract_readme_present(report)
    if field_id == "languages.available":
        return _extract_languages_available(report)
    if field_id == "activity.commits":
        return _extract_activity_section(report, "commits")
    if field_id == "activity.issues":
        return _extract_activity_section(report, "issues")
    if field_id == "activity.pull_requests":
        return _extract_activity_section(report, "pull_requests")
    if field_id == "activity.releases":
        return _extract_activity_section(report, "releases")
    if field_id == "activity.tags":
        return _extract_activity_section(report, "tags")
    if field_id == "activity.contributors":
        return _extract_activity_section(report, "contributors")
    if field_id == "forks":
        return _extract_forks(report)
    return _not_recorded("unsupported_field")


def _classify(left: dict[str, Any], right: dict[str, Any]) -> str:
    if left.get("state") != "recorded" or right.get("state") != "recorded":
        return "not_recorded"
    return "unchanged" if left.get("value") == right.get("value") else "changed"


def compare_snapshots(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    """Compare two stored snapshot records (same repo)."""
    left_key = snapshot_repo_key(left)
    right_key = snapshot_repo_key(right)
    if left_key is None or right_key is None:
        raise ValueError("Both snapshots must have a valid repository identity.")
    if left_key != right_key:
        raise ValueError("Snapshots must belong to the same repository.")

    left_report = left.get("report") if _is_dict(left.get("report")) else {}
    right_report = right.get("report") if _is_dict(right.get("report")) else {}

    comparisons: list[dict[str, Any]] = []
    counts = {"changed": 0, "unchanged": 0, "not_recorded": 0}
    for spec in COMPARISON_FIELDS:
        left_value = _extract_field(spec["id"], left_report)
        right_value = _extract_field(spec["id"], right_report)
        status = _classify(left_value, right_value)
        counts[status] += 1
        comparisons.append(
            {
                "field_id": spec["id"],
                "label": spec["label"],
                "group": spec["group"],
                "status": status,
                "left": left_value,
                "right": right_value,
            }
        )

    return {
        "repository": {
            "repo_owner": left_key[0],
            "repo_name": left_key[1],
            "identity": f"{left_key[0]}/{left_key[1]}",
        },
        "left_snapshot": {
            "snapshot_id": left.get("snapshot_id"),
            "saved_at": left.get("saved_at"),
            "source_collected_at": left.get("source_collected_at"),
            "target_owner": left.get("target_owner"),
            "target_repo": left.get("target_repo"),
        },
        "right_snapshot": {
            "snapshot_id": right.get("snapshot_id"),
            "saved_at": right.get("saved_at"),
            "source_collected_at": right.get("source_collected_at"),
            "target_owner": right.get("target_owner"),
            "target_repo": right.get("target_repo"),
        },
        "summary": {
            "total_fields": len(comparisons),
            **counts,
        },
        "comparisons": comparisons,
        "notes": [
            "Comparison uses only stored snapshot data. No GitHub data was recollected.",
            "Only the fixed whitelist of observable fields listed in comparisons is compared.",
            "Statuses: changed = recorded on both sides with different values; unchanged = recorded on both sides with same value; not_recorded = missing evidence on one or both sides.",
            "This comparison reports observable differences only. It does not score, rank, predict, or explain why changes happened.",
        ],
    }
