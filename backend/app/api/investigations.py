from flask import Blueprint, current_app, jsonify, request

from app.services.activity_collector import collect_activity_evidence
from app.services.assessment import build_assessment
from app.services.collector import collect_core_evidence
from app.services.fork_collector import collect_fork_evidence
from app.services.github_client import GitHubClient
from app.services.investigation_store import (
    SAVE_WARNING,
    get_snapshot,
    list_snapshots,
    save_snapshot,
)
from app.services.snapshot_compare import compare_snapshots
from app.services.repo_url import parse_github_repo_url

bp = Blueprint("investigations", __name__)
HISTORY_UNAVAILABLE_MESSAGE = "Saved investigation history is temporarily unavailable."


def _history_unavailable_response():
    return (
        jsonify(
            {
                "error": {
                    "code": "history_unavailable",
                    "message": HISTORY_UNAVAILABLE_MESSAGE,
                }
            }
        ),
        403,
    )


@bp.post("/investigations/validate")
def validate_investigation_target():
    """Phase 1A: validate/normalize a GitHub repo URL (no GitHub API call).

    This confirms frontend-backend connectivity and input handling. It does NOT
    verify repository existence, activity, or abandonment.
    """
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return (
            jsonify(
                {
                    "error": {
                        "code": "invalid_json",
                        "message": "Request body must be a JSON object with a 'url' field.",
                    }
                }
            ),
            400,
        )

    repo_ref, error = parse_github_repo_url(payload.get("url"))
    if error:
        return (
            jsonify(
                {
                    "error": {
                        "code": "invalid_repo_url",
                        "message": error,
                    }
                }
            ),
            400,
        )

    assert repo_ref is not None
    return jsonify(
        {
            "valid": True,
            "input_url": payload.get("url"),
            "normalized_url": repo_ref.url,
            "owner": repo_ref.owner,
            "repo": repo_ref.repo,
            "next_phase": "Choose Investigate repository to collect bounded public GitHub evidence and view the qualitative assessment.",
            "note": "Validation only. No repository data was fetched and no claims were made.",
        }
    )


@bp.post("/investigations")
def create_investigation():
    """Phase 1B Milestone 2: collect raw observable GitHub evidence.

    GitHubClientError is handled centrally by the app error handler, which
    returns a fixed, sanitized JSON error without leaking tokens or bodies.
    """
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return (
            jsonify(
                {
                    "error": {
                        "code": "invalid_json",
                        "message": "Request body must be a JSON object with a 'url' field.",
                    }
                }
            ),
            400,
        )

    repo_ref, error = parse_github_repo_url(payload.get("url"))
    if error:
        return (
            jsonify(
                {
                    "error": {
                        "code": "invalid_repo_url",
                        "message": error,
                    }
                }
            ),
            400,
        )

    assert repo_ref is not None
    client = GitHubClient()
    core = collect_core_evidence(repo_ref, client=client)
    activity = collect_activity_evidence(
        repo_ref,
        client=client,
        default_branch=core["repository"].get("default_branch"),
    )
    forks = collect_fork_evidence(repo_ref, client=client)

    result = dict(core)
    result["activity"] = activity["activity"]
    result["forks"] = forks["forks"]
    result["sources"] = core["sources"] + activity["sources"] + forks["sources"]
    result["unavailable_sections"] = (
        core["unavailable_sections"]
        + activity["unavailable_sections"]
        + forks["unavailable_sections"]
    )
    result["partial"] = bool(result["unavailable_sections"])
    result["assessment"] = build_assessment(result)

    # Save the full report payload as-is (immutable snapshot). DB-generated
    # metadata is returned separately to avoid circular data.
    response = dict(result)
    if not current_app.config.get("ENABLE_INVESTIGATION_HISTORY", False):
        # Privacy-safe default: do not store anonymous visitor reports.
        response["saved"] = False
        response["snapshot_id"] = None
        response["save_warning"] = SAVE_WARNING
        return jsonify(response), 200

    try:
        saved = save_snapshot(repo_ref, result)
    except Exception:
        response["saved"] = False
        response["snapshot_id"] = None
        response["save_warning"] = SAVE_WARNING
        return jsonify(response), 200

    response["saved"] = True
    response["snapshot_id"] = saved["snapshot_id"]
    response["saved_at"] = saved.get("saved_at")
    return jsonify(response), 200


@bp.get("/investigations")
def list_investigation_snapshots():
    """List recent saved investigation snapshots (metadata only)."""
    if not current_app.config.get("ENABLE_INVESTIGATION_HISTORY", False):
        return _history_unavailable_response()
    owner = request.args.get("owner")
    repo = request.args.get("repo")
    url = request.args.get("url")
    if (owner and not repo) or (repo and not owner):
        return (
            jsonify(
                {
                    "error": {
                        "code": "invalid_request",
                        "message": "Provide both 'owner' and 'repo' together, or provide 'url'.",
                    }
                }
            ),
            400,
        )
    if url:
        _ref, url_error = parse_github_repo_url(url)
        if url_error:
            return (
                jsonify({"error": {"code": "invalid_repo_url", "message": url_error}}),
                400,
            )
    if owner and repo:
        _ref, repo_error = parse_github_repo_url(f"https://github.com/{owner.strip()}/{repo.strip()}")
        if repo_error:
            return (
                jsonify({"error": {"code": "invalid_repo_url", "message": repo_error}}),
                400,
            )

    try:
        items = list_snapshots(owner=owner, repo=repo, url=url, limit=request.args.get("limit"))
    except Exception:
        # Input validation is handled above; any store/DB/config failure here is
        # returned as a fixed sanitized response (never leak DB details).
        return (
            jsonify(
                {
                    "error": {
                        "code": "history_unavailable",
                        "message": "Saved investigation history could not be loaded.",
                    }
                }
            ),
            503,
        )

    return jsonify({"items": items, "count": len(items)}), 200


@bp.get("/investigations/<int:snapshot_id>")
def get_investigation_snapshot(snapshot_id: int):
    """Return one immutable saved investigation snapshot (exact stored report)."""
    if not current_app.config.get("ENABLE_INVESTIGATION_HISTORY", False):
        return _history_unavailable_response()
    try:
        snapshot = get_snapshot(snapshot_id)
    except Exception:
        # Never leak DB/config details.
        return (
            jsonify(
                {
                    "error": {
                        "code": "history_unavailable",
                        "message": "The saved investigation could not be loaded.",
                    }
                }
            ),
            503,
        )

    if snapshot is None:
        return (
            jsonify(
                {
                    "error": {
                        "code": "snapshot_not_found",
                        "message": "Saved investigation snapshot was not found.",
                    }
                }
            ),
            404,
        )

    return jsonify(snapshot), 200


@bp.get("/investigations/compare")
def compare_investigation_snapshots():
    """Compare two saved snapshots for the same repository (no GitHub recollection)."""
    if not current_app.config.get("ENABLE_INVESTIGATION_HISTORY", False):
        return _history_unavailable_response()
    left_raw = request.args.get("left")
    right_raw = request.args.get("right")

    def _parse_id(name: str, raw: str | None):
        if raw is None or not str(raw).strip():
            return None, f"Query parameter '{name}' is required."
        try:
            value = int(raw)
        except (TypeError, ValueError):
            return None, f"Query parameter '{name}' must be a positive integer."
        if value < 1:
            return None, f"Query parameter '{name}' must be a positive integer."
        return value, None

    left_id, left_err = _parse_id("left", left_raw)
    if left_err:
        return jsonify({"error": {"code": "invalid_request", "message": left_err}}), 400
    right_id, right_err = _parse_id("right", right_raw)
    if right_err:
        return jsonify({"error": {"code": "invalid_request", "message": right_err}}), 400
    if left_id == right_id:
        return (
            jsonify(
                {
                    "error": {
                        "code": "invalid_request",
                        "message": "Choose two different snapshots to compare.",
                    }
                }
            ),
            400,
        )

    try:
        left = get_snapshot(left_id)
        right = get_snapshot(right_id)
    except Exception:
        return (
            jsonify(
                {
                    "error": {
                        "code": "history_unavailable",
                        "message": "Saved investigation snapshots could not be loaded for comparison.",
                    }
                }
            ),
            503,
        )

    missing = []
    if left is None:
        missing.append(left_id)
    if right is None:
        missing.append(right_id)
    if missing:
        return (
            jsonify(
                {
                    "error": {
                        "code": "snapshot_not_found",
                        "message": "One or more saved snapshots were not found.",
                        "missing_snapshot_ids": missing,
                    }
                }
            ),
            404,
        )

    try:
        comparison = compare_snapshots(left, right)
    except ValueError as err:
        msg = str(err)
        if "same repository" in msg.lower():
            code = "different_repositories"
            message = "Snapshots must belong to the same repository."
        else:
            code = "invalid_request"
            message = "Snapshots could not be compared."
        return jsonify({"error": {"code": code, "message": message}}), 400
    except Exception:
        return (
            jsonify(
                {
                    "error": {
                        "code": "history_unavailable",
                        "message": "Saved investigation snapshots could not be compared.",
                    }
                }
            ),
            503,
        )

    return jsonify(comparison), 200