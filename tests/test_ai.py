"""Tests for Adaption AI integration, honest error handling, and Sentinel Assistant."""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch


def test_ai_missing_api_key_handled_honestly(app_and_client):
    """Missing ADAPTION_API_KEY must report not_configured and never fabricate AI output."""
    _app, client, _db_path, demo_url = app_and_client

    status = client.get("/api/ai/status").get_json()
    assert status["configured"] is False

    test_conn = client.post("/api/ai/test")
    assert test_conn.status_code == 503
    assert test_conn.get_json()["status"] == "not_configured"

    # Trigger incident without API key
    site = client.post(
        "/api/websites",
        json={"name": "Demo", "url": demo_url, "check_now": False},
    ).get_json()["website"]
    import requests
    requests.post(f"{demo_url}/demo/fail", json={"status_code": 503}, timeout=5)
    client.post(f"/api/websites/{site['id']}/check")

    inc = client.get("/api/incidents").get_json()["incidents"][0]
    assert inc["ai_analysis_status"] == "not_configured"


def test_ai_analysis_with_mocked_adaption_sdk_and_api_errors(app_and_client):
    """Verify Adaption SDK responses.create integration, structured parsing, and error handling."""
    app, client, _db_path, demo_url = app_and_client
    app.config["ADAPTION_API_KEY"] = "pt_live_fake_test_key_12345"

    fake_json = json.dumps(
        {
            "root_cause": "Upstream demo worker crashed returning HTTP 503.",
            "simple_explanation": "The demo service is temporarily unavailable.",
            "recommended_action": "Restart the local demo application service.",
            "recommendation_reason": "Restarting restores the worker pool cleanly.",
            "severity": "high",
            "verification_steps": "1. Probe /health for HTTP 200.\n2. Confirm latency < 500ms.",
        }
    )

    mock_client = MagicMock()
    mock_client.responses.create.return_value = SimpleNamespace(output_text=fake_json)

    import requests
    site = client.post(
        "/api/websites",
        json={"name": "Demo AI", "url": demo_url, "check_now": False},
    ).get_json()["website"]
    requests.post(f"{demo_url}/demo/fail", json={"status_code": 503}, timeout=5)

    with patch("app.ai_analyzer.Adaption", return_value=mock_client):
        client.post(f"/api/websites/{site['id']}/check")

        # Verify model qwen3.5-397b was called via responses.create
        assert mock_client.responses.create.called
        call_kwargs = mock_client.responses.create.call_args.kwargs
        assert call_kwargs["model"] == "qwen3.5-397b"

        inc = client.get("/api/incidents").get_json()["incidents"][0]
        assert inc["ai_analysis_status"] == "completed"
        assert "worker crashed" in inc["root_cause"]

        # Test Sentinel Assistant chat uses Adaption and stores history
        mock_client.responses.create.return_value = SimpleNamespace(
            output_text="Demo AI is returning HTTP 503. Please review and approve recovery."
        )
        chat_resp = client.post(
            "/api/assistant/chat",
            json={"message": "Why is my website down?", "input_mode": "voice"},
        )
        assert chat_resp.status_code == 200
        assert "HTTP 503" in chat_resp.get_json()["reply"]
        history = client.get("/api/assistant/history").get_json()["messages"]
        assert len(history) == 2
        assert history[0]["input_mode"] == "voice"

    # Verify invalid key / quota error handling does not leak API key
    mock_client.responses.create.side_effect = RuntimeError(
        "401 Unauthorized for key pt_live_fake_test_key_12345"
    )
    with patch("app.ai_analyzer.Adaption", return_value=mock_client):
        fail_ai = client.post(f"/api/incidents/{inc['id']}/analyze")
        assert fail_ai.status_code == 502
        err_msg = fail_ai.get_json()["ai_analysis"]["error_message"]
        assert "pt_live_fake_test_key_12345" not in err_msg
        assert "authentication" in err_msg.lower()

    # Ensure API settings endpoint never leaks ADAPTION_API_KEY
    settings_text = client.get("/api/settings").get_data(as_text=True)
    assert "pt_live_fake_test_key_12345" not in settings_text
