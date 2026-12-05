"""Tests for mandatory developer approval, rejection, safety restrictions, and demo recovery."""

from unittest.mock import patch
import requests


def _setup_failing_demo_incident(client, demo_url):
    site = client.post(
        "/api/websites",
        json={"name": "Demo Service", "url": demo_url, "check_now": True},
    ).get_json()["website"]
    requests.post(f"{demo_url}/demo/fail", json={"status_code": 503}, timeout=5)
    client.post(f"/api/websites/{site['id']}/check")
    incidents = client.get("/api/incidents").get_json()["incidents"]
    return site["id"], incidents[0]["id"]


def test_recovery_blocked_without_approval_and_voice_cannot_approve(app_and_client):
    """Recovery must not run before explicit approval, and voice commands cannot approve."""
    _app, client, _db_path, demo_url = app_and_client
    _site_id, incident_id = _setup_failing_demo_incident(client, demo_url)

    # Attempt direct execution without approval -> 403
    exec_resp = client.post(f"/api/recovery/{incident_id}/execute", json={"source": "ui"})
    assert exec_resp.status_code == 403

    # Attempt approval via voice source -> 403
    voice_approve = client.post(
        f"/api/recovery/{incident_id}/approve",
        json={"source": "voice", "decided_by": "VoiceAssistant"},
    )
    assert voice_approve.status_code == 403


def test_developer_rejection_prevents_recovery(app_and_client):
    """Rejecting recovery permanently blocks execution and prevents duplicate approval."""
    _app, client, _db_path, demo_url = app_and_client
    _site_id, incident_id = _setup_failing_demo_incident(client, demo_url)

    rej = client.post(
        f"/api/recovery/{incident_id}/reject",
        json={"decided_by": "SeniorDev", "decision_note": "Investigating manually"},
    )
    assert rej.status_code == 200
    assert rej.get_json()["decision"] == "rejected"

    # Execution after rejection is forbidden
    exec_resp = client.post(f"/api/recovery/{incident_id}/execute", json={"source": "ui"})
    assert exec_resp.status_code == 403

    # Duplicate approval attempt is rejected (409)
    dup = client.post(
        f"/api/recovery/{incident_id}/approve",
        json={"source": "ui", "decided_by": "SeniorDev"},
    )
    assert dup.status_code == 409


def test_external_website_recovery_restricted(app_and_client):
    """Automated recovery must be blocked for non-demo external websites."""
    _app, client, _db_path, _demo_url = app_and_client

    class DownResp:
        status_code = 503
        url = "https://external-example.org"
        headers = {}
        content = b"down"
        text = "down"

    with patch("app.monitoring.requests.get", return_value=DownResp()):
        reg = client.post(
            "/api/websites",
            json={"name": "External Site", "url": "https://external-example.org", "check_now": True},
        )
        assert reg.status_code == 201

    incident_id = client.get("/api/incidents").get_json()["incidents"][0]["id"]
    approve_resp = client.post(
        f"/api/recovery/{incident_id}/approve",
        json={"source": "ui", "execute_immediately": True},
    )
    assert approve_resp.status_code == 403
    assert approve_resp.get_json()["execution"]["recovery_status"] == "manual_required"


def test_end_to_end_demo_approval_recovery_and_verification(app_and_client):
    """Full end-to-end demo: fail -> detect -> approve -> recover -> verify HTTP 200 -> new incident on next fail."""
    _app, client, _db_path, demo_url = app_and_client
    site_id, incident_id = _setup_failing_demo_incident(client, demo_url)

    # Developer clicks APPROVE RECOVERY in UI
    approve_resp = client.post(
        f"/api/recovery/{incident_id}/approve",
        json={"source": "ui", "decided_by": "Developer", "execute_immediately": True},
    )
    assert approve_resp.status_code == 200
    body = approve_resp.get_json()
    assert body["execution_ok"] is True
    assert body["execution"]["verification_result"] == "Recovery Successful"
    assert body["execution"]["verification_http_status"] == 200

    # Website & dashboard KPIs reflect recovery
    site_after = client.get(f"/api/websites/{site_id}").get_json()["website"]
    assert site_after["status"] == "healthy"
    assert site_after["last_http_status"] == 200

    stats = client.get("/api/dashboard/stats").get_json()["kpis"]
    assert stats["successful_recoveries"] == 1
    assert stats["pending_approvals"] == 0

    # Failure after recovery creates a NEW incident
    requests.post(f"{demo_url}/demo/fail", json={"status_code": 500}, timeout=5)
    client.post(f"/api/websites/{site_id}/check")
    incidents = client.get("/api/incidents").get_json()["incidents"]
    assert len(incidents) == 2
