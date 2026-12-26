from flask import Blueprint, jsonify, request

from app.services.activity_collector import collect_activity_evidence
from app.services.assessment import build_assessment
from app.services.collector import collect_core_evidence
from app.services.fork_collector import collect_fork_evidence
from app.services.github_client import GitHubClient
from app.services.repo_url import parse_github_repo_url

bp = Blueprint("investigations", __name__)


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
    return jsonify(result), 200
