"""Tests for startup, SQLite schema, website registration, SSRF protection, and monitoring."""

from unittest.mock import patch
import requests

from app.database import db_session
from app.monitoring import probe_website


def test_app_startup_and_pages_load(app_and_client):
    """Verify application starts and all 8 sidebar page routes return HTTP 200."""
    _app, client, _db_path, _demo_url = app_and_client
    for route in [
        "/",
        "/monitoring",
        "/incidents",
        "/ai-analysis",
        "/recovery",
        "/history",
        "/assistant",
        "/settings",
    ]:
        resp = client.get(route)
        assert resp.status_code == 200, f"Route {route} failed with {resp.status_code}"


def test_database_initialization(app_and_client):
    """Verify all required SQLite tables and default settings rows exist."""
    _app, _client, db_path, _demo_url = app_and_client
    expected_tables = {
        "websites",
        "incidents",
        "ai_analyses",
        "recovery_actions",
        "approvals",
        "notifications",
        "voice_settings",
        "chat_history",
        "monitoring_history",
        "monitoring_settings",
    }
    with db_session(db_path) as conn:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        table_names = {r["name"] for r in rows}
    assert expected_tables.issubset(table_names)


def test_ssrf_protection_and_website_registration(app_and_client):
    """Verify SSRF targets are blocked while public and authorized demo URLs register."""
    _app, client, _db_path, demo_url = app_and_client

    for bad_url in [
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:9999/admin",
        "http://10.0.0.5/internal",
        "ftp://example.com/file",
        "file:///etc/passwd",
    ]:
        resp = client.post(
            "/api/websites",
            json={"name": "Blocked Target", "url": bad_url, "check_now": False},
        )
        assert resp.status_code == 400, f"Expected 400 for {bad_url}, got {resp.status_code}"

    # Authorized demo URL registers cleanly and passes live check
    ok_resp = client.post(
        "/api/websites",
        json={"name": "Authorized Demo", "url": demo_url, "check_interval": 10, "check_now": True},
    )
    assert ok_resp.status_code == 201
    site = ok_resp.get_json()["website"]
    assert site["status"] == "healthy"
    assert site["last_http_status"] == 200
    assert site["last_response_time_ms"] is not None

    # Duplicate URL returns 409
    dup_resp = client.post(
        "/api/websites",
        json={"name": "Duplicate Demo", "url": demo_url, "check_now": False},
    )
    assert dup_resp.status_code == 409


def test_website_update_disable_and_delete(app_and_client):
    """Verify editing, disabling, and deleting monitored websites."""
    _app, client, _db_path, demo_url = app_and_client
    created = client.post(
        "/api/websites",
        json={"name": "Demo Site", "url": demo_url, "check_now": False},
    ).get_json()["website"]
    site_id = created["id"]

    upd = client.put(
        f"/api/websites/{site_id}",
        json={"name": "Updated Demo", "check_interval": 25, "is_enabled": False},
    )
    assert upd.status_code == 200
    assert upd.get_json()["website"]["name"] == "Updated Demo"
    assert upd.get_json()["website"]["status"] == "inactive"

    deleted = client.delete(f"/api/websites/{site_id}")
    assert deleted.status_code == 200
    assert client.get(f"/api/websites/{site_id}").status_code == 404


def test_http_error_and_network_failure_detection():
    """Verify HTTP 500, 502, 503, timeout, DNS failure, and connection error detection."""
    class FakeResp:
        def __init__(self, code):
            self.status_code = code
            self.url = "https://example.com"
            self.headers = {"Server": "test"}
            self.content = b"err"
            self.text = "error"

    for code, expected_type in [
        (500, "HTTP_500_INTERNAL_SERVER_ERROR"),
        (502, "HTTP_502_BAD_GATEWAY"),
        (503, "HTTP_503_SERVICE_UNAVAILABLE"),
    ]:
        with patch("app.monitoring.requests.get", return_value=FakeResp(code)):
            res = probe_website("https://example.com", timeout=5)
            assert res["status"] == "down"
            assert res["http_status_code"] == code
            assert res["error_type"] == expected_type

    with patch("app.monitoring.requests.get", side_effect=requests.exceptions.Timeout("timed out")):
        res = probe_website("https://example.com", timeout=5)
        assert res["status"] == "down"
        assert res["error_type"] == "REQUEST_TIMEOUT"

    with patch(
        "app.monitoring.requests.get",
        side_effect=requests.exceptions.ConnectionError("NameResolutionError: failed to resolve"),
    ):
        res = probe_website("https://example.com", timeout=5)
        assert res["status"] == "down"
        assert res["error_type"] == "DNS_RESOLUTION_FAILURE"
