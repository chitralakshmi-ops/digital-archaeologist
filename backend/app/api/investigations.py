from flask import Blueprint, jsonify, request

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
            "next_phase": "1B will fetch observable repository data from the GitHub REST API.",
            "note": "Validation only. No repository data was fetched and no claims were made.",
        }
    )
