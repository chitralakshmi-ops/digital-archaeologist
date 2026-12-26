# Evidence interpretation rules (Milestone 4A; Milestone 5B fork observations)

Digital Archaeologist separates **verified facts**, **indicators**, **assumptions / unknowns**, and **limitations**. The assessment is a deterministic, additive layer over raw evidence collected by `backend/app/services/collector.py`, `backend/app/services/activity_collector.py`, and `backend/app/services/fork_collector.py` (bounded direct-fork evidence only). It makes no new GitHub calls, never mutates raw evidence, and produces **no numerical score, health category, abandonment verdict, revival probability, recommendation, successor claim, or claim about maintainer intent**.

## Taxonomy

| Category | Meaning |
|---|---|
| `facts` | Concise summaries of directly observed fields; scalar summaries only, no copied arrays, README content, or language byte maps. |
| `indicators` | One cautious, observable interpretation per item; every item contains exactly one claim with exact field-level `evidence_refs`. |
| `assumptions` | Fixed statements about what public GitHub data cannot establish. Never derived from evidence and never presented as fact. |
| `limitations` | Neutral statements about missing, invalid, truncated, unavailable, or empty evidence, with exact `reason` wording where available. |
| `summary` | Neutral synthesis of emitted indicator IDs and fact groups; no rating or verdict. |

Each `evidence_refs` entry has `field_path` (a real path in the collected response, with `[]` denoting collection fields) and `source_api_url` (copied from the corresponding collected section). References are emitted only when the field has a non-null value and the URL is present in the evidence.

## Fixed indicator rules and output order

Indicators are emitted in this exact, stable order (`INDICATOR_ORDER` in `backend/app/services/assessment.py`). Each fires only when its own required evidence exists; otherwise no claim is emitted. Missing or unusable required evidence produces a neutral limitation when that condition is represented by an explicit limitation rule (for example unavailable sections, invalid counts, or unusable repository/core metadata). If a timestamp set contains only missing, blank, or unparseable values, the corresponding timestamp indicator is omitted and no separate "malformed timestamp" limitation is emitted.

| # | ID | Exact condition | Single claim | Exact `field_path` ref(s) |
|---|---|---|---|---|
| 1 | `archived_status` | `repository.archived` is bool | GitHub reports `archived` as `<bool>` | `repository.archived` |
| 2 | `disabled_status` | `repository.disabled` is bool | GitHub reports `disabled` as `<bool>` | `repository.disabled` |
| 3 | `reported_push_timestamp` | `repository.pushed_at` non-empty string | GitHub reports `pushed_at` as `<value>` (repository-level metadata) | `repository.pushed_at` |
| 4 | `committed_at_newest` | `activity.commits.status == "ok"` and ≥1 parseable ISO-8601 `committed_at` | Newest observed commit `committed_at` is `<value>` | `activity.commits.items[].committed_at` |
| 5 | `authored_at_newest` | `activity.commits.status == "ok"` and ≥1 parseable ISO-8601 `authored_at` | Newest observed commit `authored_at` is `<value>` | `activity.commits.items[].authored_at` |
| 6 | `release_count` | `activity.releases.status == "ok"` | N release record(s) observed | `activity.releases.items` |
| 7 | `release_published_at_newest` | above and ≥1 parseable ISO-8601 `published_at` | Newest observed release `published_at` is `<value>` | `activity.releases.items[].published_at` |
| 8 | `tag_count` | `activity.tags.status == "ok"` | N tag record(s) observed; no tag timestamps exist | `activity.tags.items` |
| 9 | `issue_open_count` | `activity.issues.status == "ok"` and `counts.open` valid | Observed issue `counts.open` is N | `activity.issues.counts.open` |
| 10 | `issue_closed_count` | above for `counts.closed` | Observed issue `counts.closed` is N | `activity.issues.counts.closed` |
| 11 | `issue_updated_at_newest` | above and ≥1 parseable ISO-8601 `updated_at` in `open[]`/`closed[]` | Newest observed issue `updated_at` is `<value>` | `activity.issues.open[].updated_at`, `activity.issues.closed[].updated_at` (only contributing arrays) |
| 12 | `pr_open_count` | `activity.pull_requests.status == "ok"` and `counts.open` valid | Observed PR `counts.open` is N | `activity.pull_requests.counts.open` |
| 13 | `pr_closed_count` | above for `counts.closed` | Observed PR `counts.closed` is N | `activity.pull_requests.counts.closed` |
| 14 | `pr_merged_at_newest` | above and ≥1 parseable ISO-8601 `merged_at` in `open[]`/`closed[]` | Newest observed PR `merged_at` is `<value>` | `activity.pull_requests.open[].merged_at`, `activity.pull_requests.closed[].merged_at` (only contributing arrays) |
| 15 | `contributor_count` | `activity.contributors.status == "ok"` | N contributor record(s) observed | `activity.contributors.items` |
| 16 | `contributor_max_contributions` | above and ≥1 valid `contributions` | Highest observed `contributions` value is K | `activity.contributors.items[].contributions` |
| 17 | `readme_present` | `readme.present is True` | A README was retrieved from GitHub | `readme.present` |
| 18 | `license_metadata` | `repository.license` has non-empty `name`/`spdx_id` | GitHub metadata reports license fields | `repository.license.name`, `repository.license.spdx_id` |

### Specific rules
- **Commit timestamps:** `committed_at` and `authored_at` are scanned and reported as separate indicators. They are never mixed, substituted, or compared as interchangeable evidence. "Newest" means the latest chronological instant parsed from ISO-8601 values of that one field: timezone-aware offsets are compared in UTC, naive timestamps are treated as UTC, malformed/unparseable values are ignored, and the original timestamp string is reported unchanged.
- **Count validation:** a count is valid only if it is an `int` (excluding `bool`) `>= 0`. Missing or invalid counts emit a neutral limitation and **no count indicator**; they are never coerced to zero. This applies to `activity.issues.counts` and `activity.pull_requests.counts`, and to observed `contributions` values.
- **Independent activity categories:** commits, push metadata, releases, tags, issues, pull requests, and contributors are interpreted independently. Missing evidence in one category never suppresses or implies anything about another.
- **Count provenance:** `activity.issues.counts.open` (bounded observed issue items, PRs excluded) is not asserted equal to `repository.open_issues_count` (GitHub-reported, different endpoint).
- **Tags:** the GitHub tags endpoint provides no timestamps; tag order is not treated as chronological and tag recency is never inferred.
- **Alternative interpretations:** activity-derived indicators include concise, fixed alternatives (e.g., work occurring outside commits or through off-GitHub coordination) to prevent misleading single-cause readings.

## Limitations

Limitations are derived deterministically from evidence state, in fixed order:
- `partial=True` → lists `unavailable_sections` verbatim with no negative inference.
- `readme` / `languages` explicitly unavailable (`present`/`available` is `False`) → exact static `reason` wording from the collected section.
- `readme` / `languages` availability unknown (`present`/`available` is neither `True` nor `False`, including `None`, missing, or non-boolean values) → neutral wording stating availability is not recorded as a boolean and no conclusion is drawn from that section.
- `activity.rate_limit_snapshot.status == "unavailable"` → static `reason` wording.
- Each of the 6 activity sections with `status == "unavailable"` → static `reason` wording:
  - `computing`: GitHub was computing contributor statistics at collection time (HTTP 202); no contributor conclusion is drawn.
  - `github_conflict`: GitHub returned HTTP 409 for this section; it is treated as unavailable evidence, not as inactivity.
  - `not_found`: GitHub returned HTTP 404 for this resource; no data was observed here.
  - `unexpected_response`, `invalid_response`, `github_timeout`, `github_unavailable`, `github_rate_limit`, `unsupported_encoding`, `invalid_content`: neutral static wording stating the section could not be read.
- Each activity section with `truncated=True` → counts and timestamps describe observed items only.
- Missing/invalid `counts.open` or `counts.closed` → no count emitted, no zero substituted.
- Unusable `repository.archived` / `repository.disabled` (not a boolean) → field absent from metadata, no conclusion drawn.
- Unusable `repository.pushed_at` (missing, `null`, empty, or whitespace-only string) → field absent from metadata, no conclusion drawn.
- Unusable `repository.license` (missing/`null`, empty object, or object with no non-empty `name`/`spdx_id`) → field absent from metadata, no conclusion drawn. Empty/blank license metadata is also excluded from `repository_metadata` facts and evidence references.
- Commits `ok` → `committed_at`/`authored_at` non-interchangeability; tags `ok` → no tag timestamps.
- All activity sections `ok` with zero observed items → describes collected pages only, not evidence that work stopped.
- Zero indicators formed → summary explicitly states insufficient evidence with no inference about repository status.

Because `unavailable_sections` intentionally omits activity `not_found`/`github_conflict` and core `not_found`, limitation generation reads each section's `status`, `reason`, `present`, and `available` directly.

## Milestone 5B: bounded direct-fork observations (neutral)

Milestone 5 adds only bounded direct-fork evidence (`GET /repos/{owner}/{repo}/forks`, `per_page=30`, `sort=newest`, max 2 pages). There is no recursive fork traversal, no extra per-fork API call, and no ranking, scoring, successor selection, or revival recommendation.

Fork evidence is represented as neutral **facts** and **limitations** only (no new indicators and no change to `INDICATOR_ORDER` or summary indicator logic):
- `forks_collection_status`: reports observed `status`, `pages_fetched`, and `truncated` when bounds/status are recognizable; otherwise emits a neutral non-recognized-status/bounds limitation path.
- `forks_collected_count`: emits the number of collected fork records only when `status == "ok"` and `items` is a list (counting dictionary records only).
- `forks_newest_pushed_at`: emits the newest chronologically valid `pushed_at` among collected fork records (ISO-8601 parsed in UTC; malformed/missing values ignored; original string preserved).
- `forks_archived_status`: emits observed boolean `archived` counts (`true`/`false`) among collected fork records; non-boolean/missing values are not counted as observations.

Fork limitations are deterministic and neutral: absent fork evidence, unavailable section reason (static wording), unrecognized status, truncation, invalid truncation flag, invalid/non-list `items`, no records observed, missing/unparseable `pushed_at`, missing/non-boolean `archived`, and invalid non-dictionary item records. Invalid typed values never become typed observations, and unavailable/malformed fork evidence never produces unsupported fork value facts.

## Fixed assumptions / unknowns

- `A1_maintainer_intent_unknown`: public GitHub data cannot establish why work did or did not continue, or whether maintainers intend to return.
- `A2_bounded_observation`: activity is limited to ≤2 pages × 30 items per section; unobserved records may exist.
- `A3_off_github_activity`: work or coordination may occur outside this repository's public GitHub data.
- `A4_timestamp_semantics`: GitHub-supplied timestamps and flags do not establish authorship continuity, support status, or review quality.
- `A5_revival_outcome_unknown`: revival success depends on factors absent from this evidence (dependencies, compatibility, community, licensing review, goals).

## Determinism and compatibility

`build_assessment(evidence)` is a pure function: identical input always returns identical output, with fixed rule order, no clock calls, no randomness, no unordered set iteration, and no mutation of the raw evidence. `assessment.collected_at` is copied from `repository.collected_at`. It is returned only as an additive top-level key on `POST /api/investigations` success responses; fatal `GitHubClientError` responses remain sanitized `{"error": ...}` without an assessment.
