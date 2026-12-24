import os
from pathlib import Path

from dotenv import load_dotenv

# Load .env from repo root if present (local dev convenience).
ROOT_ENV = Path(__file__).resolve().parents[2] / ".env"
load_dotenv(ROOT_ENV)


class Config:
    # Debug is opt-in for local development only; never enable outside local.
    DEBUG = os.getenv("FLASK_DEBUG", "0") == "1"
    HOST = os.getenv("FLASK_HOST", "127.0.0.1")
    PORT = int(os.getenv("FLASK_PORT", "5000"))
    CORS_ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    # Optional: raises the GitHub REST API rate limit. Never log or expose this value.
    GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()

    @classmethod
    def cors_origins(cls) -> list[str]:
        return [origin.strip() for origin in cls.CORS_ORIGINS.split(",") if origin.strip()]
