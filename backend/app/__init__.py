import secrets

from flask import Flask, jsonify
from flask_cors import CORS

from . import auth
from .config import Config
from .services.github_client import (
    GitHubClientError,
    GitHubNotFoundError,
    GitHubRateLimitError,
    GitHubTimeoutError,
)


def _github_error_response(error: GitHubClientError):
    """Map a GitHubClientError to a fixed, sanitized JSON error response.

    Never include exception text, server-supplied error bodies, headers, tokens,
    or request details in the response.
    """
    details: dict[str, int] = {}

    if isinstance(error, GitHubNotFoundError):
        status_code = 404
        code = "repository_not_found"
        message = "Repository or resource not found on GitHub; it may not exist or be private."
    elif error.code == "rate_limit":
        status_code = 429
        code = "github_rate_limit"
        message = "GitHub API rate limit reached. Try again later."
        if isinstance(error, GitHubRateLimitError):
            if error.reset_at is not None:
                details["reset_at"] = error.reset_at
            if error.retry_after is not None:
                details["retry_after"] = error.retry_after
    elif error.code == "auth_error":
        status_code = 502
        code = "github_auth_error"
        message = "GitHub authentication failed. Check the server configuration."
    elif error.code == "forbidden":
        status_code = 403
        code = "github_forbidden"
        message = "GitHub denied access to this resource."
    elif error.code in {"unsafe_url", "unsafe_redirect"}:
        status_code = 502
        code = "github_unsafe_response"
        message = "GitHub returned an unsafe redirect or link; the request was stopped."
    elif error.code in {"invalid_response", "unexpected_response"}:
        status_code = 502
        code = "github_invalid_response"
        message = "GitHub returned an unexpected response."
    elif isinstance(error, GitHubTimeoutError) or error.code == "timeout":
        status_code = 504
        code = "github_timeout"
        message = "GitHub did not respond in time."
    else:
        status_code = 502
        code = "github_unavailable"
        message = "The GitHub API is temporarily unavailable."

    body: dict[str, dict[str, object]] = {"error": {"code": code, "message": message}}
    if details:
        body["error"]["details"] = details
    return jsonify(body), status_code


def create_app(config_class: type[Config] = Config) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_class)

    secret_key = config_class.SECRET_KEY
    if not secret_key:
        if config_class.DEBUG:
            # Ephemeral key for local debugging only (sessions reset on restart).
            secret_key = secrets.token_hex(32)
        else:
            raise ValueError("SECRET_KEY must be set in the environment for session security.")
    app.secret_key = secret_key

    CORS(
        app,
        resources={
            r"/api/*": {
                "origins": config_class.cors_origins(),
                "methods": ["GET", "POST", "OPTIONS"],
                "allow_headers": ["Content-Type", auth.CSRF_HEADER],
                "supports_credentials": True,
            }
        },
    )

    from .api.auth import bp as auth_bp
    from .api.health import bp as health_bp
    from .api.investigations import bp as investigations_bp

    app.register_blueprint(auth_bp, url_prefix="/api")
    app.register_blueprint(health_bp, url_prefix="/api")
    app.register_blueprint(investigations_bp, url_prefix="/api")

    @app.before_request
    def load_session_user():
        auth.load_current_user()

    @app.errorhandler(GitHubClientError)
    def handle_github_client_error(error):
        return _github_error_response(error)

    @app.errorhandler(404)
    def not_found(_error):
        return {
            "error": {
                "code": "not_found",
                "message": "The requested endpoint does not exist.",
            }
        }, 404

    @app.errorhandler(405)
    def method_not_allowed(_error):
        return {
            "error": {
                "code": "method_not_allowed",
                "message": "The requested method is not allowed for this endpoint.",
            }
        }, 405

    return app
