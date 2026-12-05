"""Pytest fixtures for SENTINEL AI automated tests."""

import os
import socket
import threading
from werkzeug.serving import make_server
import pytest

from app import create_app
from app.config import TestConfig
from demo_app.server import create_demo_app


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture()
def demo_server():
    """Run the real local demo Flask app on an ephemeral localhost port."""
    port = _find_free_port()
    os.environ["DEMO_RECOVERY_TOKEN"] = "test_demo_token_123"
    demo = create_demo_app()
    server = make_server("127.0.0.1", port, demo)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{port}", "test_demo_token_123"
    server.shutdown()


@pytest.fixture()
def app_and_client(tmp_path, demo_server):
    """Create a fresh Flask app and test client backed by an isolated SQLite DB."""
    demo_url, demo_token = demo_server
    db_file = tmp_path / "test_sentinel.db"

    class IsolatedTestConfig(TestConfig):
        DATABASE_PATH = str(db_file)
        ADAPTION_API_KEY = ""
        ADAPTION_MODEL = "qwen3.5-397b"
        DEMO_SERVICE_URL = demo_url
        DEMO_RECOVERY_TOKEN = demo_token
        ENABLE_BACKGROUND_SCHEDULER = False

    app = create_app(IsolatedTestConfig)
    client = app.test_client()
    return app, client, str(db_file), demo_url
