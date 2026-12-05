"""Tests for incident deduplication, notifications, voice settings, and dashboard stats."""

import requests


def test_incident_creation_deduplication_and_notifications(app_and_client):
    """Verify continuous failures do not duplicate incidents, and notifications/stats update."""
    _app, client, _db_path, demo_url = app_and_client

    reg = client.post(
        "/api/websites",
        json={"name": "Demo App", "url": demo_url, "check_now": True},
    )
    assert reg.status_code == 201
    site_id = reg.get_json()["website"]["id"]

    # Inject HTTP 503 failure in live demo server
    fail_resp = requests.post(f"{demo_url}/demo/fail", json={"status_code": 503}, timeout=5)
    assert fail_resp.status_code == 200

    # First check detects failure and opens 1 incident
    c1 = client.post(f"/api/websites/{site_id}/check")
    assert c1.status_code == 200
    assert c1.get_json()["website"]["status"] == "down"

    # Second consecutive check while still down must NOT duplicate incident
    c2 = client.post(f"/api/websites/{site_id}/check")
    assert c2.status_code == 200

    inc_resp = client.get("/api/incidents")
    incidents = inc_resp.get_json()["incidents"]
    assert len(incidents) == 1
    assert incidents[0]["error_type"] == "HTTP_503_SERVICE_UNAVAILABLE"

    # Notifications created for failure + incident + pending approval
    notif_data = client.get("/api/notifications").get_json()
    assert notif_data["unread_count"] >= 3
    event_types = {n["event_type"] for n in notif_data["notifications"]}
    assert {"website_down", "incident_created", "approval_pending"}.issubset(event_types)

    # Mark all read and verify unread count becomes 0
    assert client.post("/api/notifications/read-all").status_code == 200
    assert client.get("/api/notifications").get_json()["unread_count"] == 0

    # Dashboard stats reflect real SQLite state
    stats = client.get("/api/dashboard/stats").get_json()
    assert stats["kpis"]["total_websites"] == 1
    assert stats["kpis"]["error_websites"] == 1
    assert stats["kpis"]["pending_approvals"] == 1
    assert stats["kpis"]["total_incidents"] == 1


def test_voice_settings_persistence(app_and_client):
    """Verify voice settings can be updated and persisted in SQLite."""
    _app, client, _db_path, _demo_url = app_and_client

    initial = client.get("/api/voice/settings").get_json()["voice_settings"]
    assert initial["auto_alerts_enabled"] == 1

    upd = client.put(
        "/api/voice/settings",
        json={"auto_alerts_enabled": False, "muted": True, "speech_rate": 1.4},
    )
    assert upd.status_code == 200
    vs = upd.get_json()["voice_settings"]
    assert vs["auto_alerts_enabled"] == 0
    assert vs["muted"] == 1
    assert vs["speech_rate"] == 1.4
