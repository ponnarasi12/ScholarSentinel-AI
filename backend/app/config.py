"""Application configuration loaded from environment variables with safe defaults."""

from dataclasses import dataclass
import os
from pathlib import Path
from dotenv import load_dotenv

# Resolve backend/ directory and project root directory
BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent

# Load optional .env files without failing if they do not exist
load_dotenv(PROJECT_ROOT / ".env")
load_dotenv(BACKEND_DIR / ".env")


def _parse_cors_origins(raw_origins: str) -> list[str]:
    """Parse a comma-separated list of allowed frontend origins."""
    origins = [origin.strip() for origin in raw_origins.split(",") if origin.strip()]
    return origins or ["http://localhost:5173", "http://127.0.0.1:5173"]


def _resolve_database_path(raw_path: str) -> Path:
    """Resolve the SQLite database path relative to backend/ if not absolute."""
    candidate = Path(raw_path)
    if candidate.is_absolute():
        return candidate
    return BACKEND_DIR / candidate


@dataclass(frozen=True)
class Settings:
    """Centralized runtime settings."""

    app_name: str = os.getenv("APP_NAME", "ScholarSentinel AI")
    app_version: str = "0.2.0"
    stage_label: str = "Stage 2: Autonomous Research Agent"
    app_env: str = os.getenv("APP_ENV", "development")
    database_path: Path = _resolve_database_path(
        os.getenv("DATABASE_PATH", "data/scholarsentinel.db")
    )
    cors_origins: tuple[str, ...] = tuple(
        _parse_cors_origins(
            os.getenv(
                "CORS_ORIGINS",
                "http://localhost:5173,http://127.0.0.1:5173,https://ponnarasi12.github.io",
            )
        )
    )
    polite_contact_email: str = os.getenv("POLITE_CONTACT_EMAIL", "").strip()
    http_timeout_seconds: float = 12.0
    http_max_retries: int = 1
    rate_limit_interval_seconds: float = 0.5
    allowlisted_hosts: tuple[str, ...] = (
        "export.arxiv.org",
        "api.crossref.org",
        "api.openalex.org",
    )
    max_query_length: int = 300
    max_result_limit: int = 25
    max_steps_per_run: int = 12
    max_requests_per_run: int = 6


settings = Settings()
