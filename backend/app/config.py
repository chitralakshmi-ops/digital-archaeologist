import os
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

# Load .env from repo root if present (local dev convenience).
ROOT_ENV = Path(__file__).resolve().parents[2] / ".env"
load_dotenv(ROOT_ENV)


def _parse_int_env(name: str, default: int) -> int:
    """Parse an integer env var without failing module import/startup.

    Validation is enforced when the value is requested by DB config helpers.
    """
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer.") from exc


def _positive_int_env(name: str, raw: object, default: int) -> int:
    """Validate an integer env var lazily so invalid values do not break import."""
    if raw is None or (isinstance(raw, str) and raw.strip() == ""):
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be an integer.") from exc
    if value < 1:
        raise ValueError(f"{name} must be a positive integer.")
    return value


class Config:
    # Debug is opt-in for local development only; never enable outside local.
    DEBUG = os.getenv("FLASK_DEBUG", "0") == "1"
    HOST = os.getenv("FLASK_HOST", "127.0.0.1")
    PORT = int(os.getenv("FLASK_PORT", "5000"))
    CORS_ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    # Optional: raises the GitHub REST API rate limit. Never log or expose this value.
    GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()

    # MySQL: explicit DB_* variables. Password is never logged or exposed; keep
    # real values in environment/secret stores (or ignored .env for local dev).
    DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
    DB_PORT = os.getenv("DB_PORT", "3306")
    DB_USER = os.getenv("DB_USER", "digital_archaeologist")
    DB_PASSWORD = os.getenv("DB_PASSWORD", "")
    DB_NAME = os.getenv("DB_NAME", "digital_archaeologist")

    # Authentication: SECRET_KEY signs the session cookie. Production must set a
    # strong random value; local DEBUG mode may use an ephemeral development key.
    SECRET_KEY = os.getenv("SECRET_KEY", "").strip()
    SESSION_COOKIE_NAME = "da_session"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "0") == "1"
    PERMANENT_SESSION_LIFETIME = 7 * 24 * 60 * 60  # 7 days, in seconds

    # RDS TLS: absolute path to the AWS CA bundle (e.g. global-bundle.pem).
    # Empty keeps local non-TLS MySQL connections working.
    DB_SSL_CA = os.getenv("DB_SSL_CA", "").strip()
    DB_REQUIRE_SSL = os.getenv("DB_REQUIRE_SSL", "0") == "1"
    # Socket timeouts (seconds) so a stalled DB never hangs a request forever.
    DB_CONNECT_TIMEOUT = os.getenv("DB_CONNECT_TIMEOUT", "10")
    DB_READ_TIMEOUT = os.getenv("DB_READ_TIMEOUT", "30")
    DB_WRITE_TIMEOUT = os.getenv("DB_WRITE_TIMEOUT", "30")

    @classmethod
    def cors_origins(cls) -> list[str]:
        """Return a deduplicated list of explicit http(s) origins.

        Wildcards are rejected so production credentials/data are never exposed
        to arbitrary websites. A same-origin reverse proxy needs no CORS entry.
        """
        raw_origins = cls.CORS_ORIGINS.split(",") if isinstance(cls.CORS_ORIGINS, str) else []
        origins: list[str] = []
        for raw in raw_origins:
            origin = raw.strip().rstrip("/")
            if not origin:
                continue
            parsed = urlparse(origin)
            if (
                "*" in origin
                or parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
                or parsed.path
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError(
                    "CORS_ORIGINS must contain only specific http(s) origins "
                    "(no wildcard, path, query, or credentials)."
                )
            if origin not in origins:
                origins.append(origin)
        return origins

    @classmethod
    def db_port(cls) -> int:
        port = _parse_int_env("DB_PORT", 3306)
        if port < 1 or port > 65535:
            raise ValueError("DB_PORT must be between 1 and 65535.")
        return port

    @classmethod
    def db_config(cls) -> dict[str, object]:
        """Connection settings for PyMySQL. Password is included only for the
        driver call site; callers must not log or serialize this dict."""
        ssl_ca = cls.DB_SSL_CA.strip() if isinstance(cls.DB_SSL_CA, str) else ""
        if cls.DB_REQUIRE_SSL and not ssl_ca:
            raise ValueError("DB_SSL_CA is required when DB_REQUIRE_SSL=1.")

        config: dict[str, object] = {
            "host": cls.DB_HOST,
            "port": cls.db_port(),
            "user": cls.DB_USER,
            "password": cls.DB_PASSWORD,
            "database": cls.DB_NAME,
            "charset": "utf8mb4",
            "connect_timeout": _positive_int_env("DB_CONNECT_TIMEOUT", cls.DB_CONNECT_TIMEOUT, 10),
            "read_timeout": _positive_int_env("DB_READ_TIMEOUT", cls.DB_READ_TIMEOUT, 30),
            "write_timeout": _positive_int_env("DB_WRITE_TIMEOUT", cls.DB_WRITE_TIMEOUT, 30),
        }
        if ssl_ca:
            config["ssl"] = {"ca": ssl_ca, "check_hostname": True}
        return config