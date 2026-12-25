from datetime import datetime, timezone

from flask import Blueprint, jsonify

bp = Blueprint("health", __name__)


@bp.get("/health")
def health():
    """Lightweight liveness/readiness check for local connectivity."""
    return jsonify(
        {
            "status": "ok",
            "service": "digital-archaeologist-api",
            "phase": "investigation-ready",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    )
