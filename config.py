"""Top-level configuration module re-exporting app.config."""

from app.config import BASE_DIR, Config, TestConfig

__all__ = ["BASE_DIR", "Config", "TestConfig"]
