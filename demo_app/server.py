"""Standalone local demo web application monitored and recovered by SENTINEL AI."""

from datetime import datetime, timezone
import os
import threading
from typing import Any

from dotenv import load_dotenv
from flask import Flask, jsonify, request

load_dotenv(override=False)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def create_demo_app() -> Flask:
    """Create the local demo Flask application with health, failure, and recovery endpoints."""
    app = Flask(__name__)
    recovery_token = os.environ.get("DEMO_RECOVERY_TOKEN", "sentinel_demo_recovery_token")

    state_lock = threading.Lock()
    state: dict[str, Any] = {
        "healthy": True,
        "failure_status_code": 503,
        "failure_reason": "",
        "restart_count": 0,
        "last_state_change": _utc_now(),
    }

    @app.route("/", methods=["GET"])
    def index():
        with state_lock:
            snapshot = dict(state)
        if snapshot["healthy"]:
            html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Apex Cloud Demo Service</title>
  <style>
    body {{ font-family: system-ui, sans-serif; background: #0b1324; color: #e2e8f0; display: flex; align-items: center; justify-content: center; min-height: 100vh; margin: 0; }}
    .card {{ background: #131f38; border: 1px solid #1e3a5f; border-radius: 14px; padding: 32px; max-width: 520px; box-shadow: 0 20px 40px rgba(0,0,0,0.4); }}
    .badge {{ display: inline-block; background: rgba(16,185,129,0.18); color: #34d399; padding: 6px 12px; border-radius: 999px; font-weight: 600; font-size: 13px; }}
    h1 {{ margin: 14px 0 8px; font-size: 24px; }}
    p {{ color: #94a3b8; line-height: 1.5; }}
    code {{ background: #0b1324; padding: 2px 6px; border-radius: 4px; color: #60a5fa; }}
  </style>
</head>
<body>
  <div class="card">
    <span class="badge">● SERVICE HEALTHY (HTTP 200)</span>
    <h1>Apex Cloud Demo Application</h1>
    <p>This local target service is running normally and ready to be monitored by <strong>SENTINEL AI</strong>.</p>
    <p>Restarts performed: <strong>{snapshot['restart_count']}</strong><br>Last state change: <code>{snapshot['last_state_change']}</code></p>
  </div>
</body>
</html>"""
            return html, 200

        code = int(snapshot["failure_status_code"])
        return (
            f"Service Unavailable (HTTP {code}): {snapshot['failure_reason'] or 'Controlled demo outage active.'}",
            code,
        )

    @app.route("/health", methods=["GET"])
    def health():
        with state_lock:
            snapshot = dict(state)
        if snapshot["healthy"]:
            return jsonify({"status": "healthy", "service": "apex-demo-app", **snapshot}), 200
        code = int(snapshot["failure_status_code"])
        return jsonify({"status": "unhealthy", "service": "apex-demo-app", **snapshot}), code

    @app.route("/demo/state", methods=["GET"])
    def demo_state():
        with state_lock:
            return jsonify(dict(state)), 200

    @app.route("/demo/fail", methods=["POST"])
    def trigger_fail():
        payload = request.get_json(silent=True) or {}
        try:
            code = int(payload.get("status_code", 503))
        except (TypeError, ValueError):
            code = 503
        if code not in (500, 502, 503):
            code = 503
        reason = str(
            payload.get("reason")
            or f"Simulated upstream worker crash returning HTTP {code}."
        )[:300]
        with state_lock:
            state["healthy"] = False
            state["failure_status_code"] = code
            state["failure_reason"] = reason
            state["last_state_change"] = _utc_now()
            snapshot = dict(state)
        return jsonify({"message": "Controlled failure activated.", **snapshot}), 200

    @app.route("/demo/recover", methods=["POST"])
    def trigger_recover():
        provided_token = request.headers.get("X-Sentinel-Recovery-Token", "")
        if provided_token != recovery_token:
            return (
                jsonify(
                    {
                        "error": "Unauthorized recovery request. Valid X-Sentinel-Recovery-Token is required."
                    }
                ),
                403,
            )
        with state_lock:
            state["healthy"] = True
            state["failure_reason"] = ""
            state["restart_count"] = int(state["restart_count"]) + 1
            state["last_state_change"] = _utc_now()
            snapshot = dict(state)
        return jsonify({"message": "Demo service restarted and restored to healthy.", **snapshot}), 200

    return app


demo_app = create_demo_app()

if __name__ == "__main__":
    host = os.environ.get("DEMO_HOST", "127.0.0.1")
    port = int(os.environ.get("DEMO_PORT", "5050"))
    print(f"Starting Local Demo Application on http://{host}:{port}")
    demo_app.run(host=host, port=port, debug=False, use_reloader=False)
