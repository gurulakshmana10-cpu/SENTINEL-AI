"""Application configuration for SENTINEL AI."""

import os
import secrets
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BASE_DIR / ".env"

if ENV_FILE.exists():
    load_dotenv(dotenv_path=ENV_FILE, override=False)


class Config:
    """Base configuration loaded securely from environment variables."""

    APP_NAME = "SENTINEL AI"
    APP_VERSION = "1.0.0"

    SECRET_KEY = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)

    INSTANCE_DIR = BASE_DIR / "instance"
    DATABASE_PATH = os.environ.get(
        "SENTINEL_DB_PATH", str(INSTANCE_DIR / "sentinel.db")
    )

    # Adaption Labs AI settings (never exposed to frontend)
    ADAPTION_API_KEY = os.environ.get("ADAPTION_API_KEY", "").strip()
    ADAPTION_MODEL = os.environ.get("ADAPTION_MODEL", "qwen3.5-397b").strip()

    # Monitoring defaults
    DEFAULT_MONITORING_INTERVAL = int(
        os.environ.get("DEFAULT_MONITORING_INTERVAL", "15")
    )
    DEFAULT_REQUEST_TIMEOUT = int(os.environ.get("DEFAULT_REQUEST_TIMEOUT", "8"))
    MONITORING_SCHEDULER_TICK = float(
        os.environ.get("MONITORING_SCHEDULER_TICK", "2.0")
    )
    ENABLE_BACKGROUND_SCHEDULER = (
        os.environ.get("ENABLE_BACKGROUND_SCHEDULER", "true").lower() == "true"
    )

    # Authorized Local Demo Service settings
    DEMO_SERVICE_URL = os.environ.get(
        "DEMO_SERVICE_URL", "http://127.0.0.1:5050"
    ).rstrip("/")
    DEMO_RECOVERY_TOKEN = os.environ.get(
        "DEMO_RECOVERY_TOKEN", "sentinel_demo_recovery_token"
    )

    # Session & security settings
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    JSON_SORT_KEYS = False


class TestConfig(Config):
    """Configuration for automated testing."""

    TESTING = True
    ENABLE_BACKGROUND_SCHEDULER = False
    SECRET_KEY = "test-secret-key-not-for-production"
