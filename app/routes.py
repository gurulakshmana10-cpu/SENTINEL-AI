"""Flask page routes and REST API endpoints for SENTINEL AI."""

import sqlite3
from typing import Any

from flask import Blueprint, current_app, jsonify, render_template, request
import requests

from app.ai_analyzer import (
    analyze_incident,
    is_api_key_configured,
    test_adaption_connectivity,
)
from app.database import db_session, row_to_dict, rows_to_dicts, utc_now_iso
from app.monitoring import (
    is_authorized_demo_url,
    run_website_check,
    validate_monitored_url,
)
from app.notifications import (
    clear_notifications,
    list_notifications,
    mark_all_notifications_read,
    mark_notification_read,
)
from app.recovery import (
    approve_recovery,
    execute_authorized_recovery,
    list_recovery_queue,
    reject_recovery,
    verify_recovery,
)
from app.voice_assistant import (
    clear_chat_history,
    get_chat_history,
    get_voice_settings,
    process_assistant_message,
    update_voice_settings,
)

bp = Blueprint("sentinel", __name__)


def _cfg(key: str, default: Any = None) -> Any:
    return current_app.config.get(key, default)


def _db_path() -> str:
    return str(current_app.config["DATABASE_PATH"])


def _get_monitoring_settings(db_path: str) -> dict[str, Any]:
    with db_session(db_path) as conn:
        row = conn.execute("SELECT * FROM monitoring_settings WHERE id = 1").fetchone()
        return row_to_dict(row) or {
            "id": 1,
            "default_interval": 15,
            "request_timeout": 8,
            "monitoring_enabled": 1,
        }


# ---------------------------------------------------------------------------
# HTML Page Routes (All 8 Sidebar Sections)
# ---------------------------------------------------------------------------


@bp.route("/")
def page_dashboard():
    return render_template("dashboard.html", active_page="overview")


@bp.route("/monitoring")
def page_monitoring():
    return render_template("monitoring.html", active_page="monitoring")


@bp.route("/incidents")
def page_incidents():
    return render_template("incidents.html", active_page="incidents")


@bp.route("/ai-analysis")
def page_ai_analysis():
    return render_template("ai_analysis.html", active_page="ai_analysis")


@bp.route("/recovery")
def page_recovery():
    return render_template("recovery.html", active_page="recovery")


@bp.route("/history")
def page_history():
    return render_template("history.html", active_page="history")


@bp.route("/assistant")
def page_assistant():
    return render_template("assistant.html", active_page="assistant")


@bp.route("/settings")
def page_settings():
    return render_template("settings.html", active_page="settings")


# ---------------------------------------------------------------------------
# Dashboard Statistics & Charts API
# ---------------------------------------------------------------------------


@bp.route("/api/dashboard/stats", methods=["GET"])
def api_dashboard_stats():
    db_path = _db_path()
    with db_session(db_path) as conn:
        websites = rows_to_dicts(conn.execute("SELECT * FROM websites").fetchall())
        total_websites = len(websites)
        healthy_websites = sum(1 for w in websites if w["status"] == "healthy")
        error_websites = sum(1 for w in websites if w["status"] == "down")
        inactive_websites = sum(
            1 for w in websites if w["status"] == "inactive" or not w["is_enabled"]
        )
        unknown_websites = sum(
            1
            for w in websites
            if w["status"] == "unknown" and w["is_enabled"]
        )

        pending_approvals_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM approvals WHERE decision = 'pending'"
        ).fetchone()
        total_incidents_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM incidents"
        ).fetchone()
        successful_recoveries_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM recovery_actions WHERE status = 'succeeded'"
        ).fetchone()

        # Incident breakdown by error type
        incident_type_rows = rows_to_dicts(
            conn.execute(
                """
                SELECT error_type, COUNT(*) AS count
                FROM incidents
                GROUP BY error_type
                ORDER BY count DESC
                LIMIT 8
                """
            ).fetchall()
        )

        # Recovery statistics breakdown
        recovery_status_rows = rows_to_dicts(
            conn.execute(
                """
                SELECT recovery_status, COUNT(*) AS count
                FROM incidents
                GROUP BY recovery_status
                """
            ).fetchall()
        )

        # Uptime & response time trends from last 30 monitoring checks
        history_rows = rows_to_dicts(
            conn.execute(
                """
                SELECT mh.checked_at, mh.status, mh.response_time_ms, w.name AS website_name
                FROM monitoring_history mh
                JOIN websites w ON w.id = mh.website_id
                ORDER BY mh.id DESC
                LIMIT 30
                """
            ).fetchall()
        )
        history_rows.reverse()

        recent_incidents = rows_to_dicts(
            conn.execute(
                """
                SELECT i.*, a.root_cause, a.recommended_action, a.severity, ap.decision AS approval_decision
                FROM incidents i
                LEFT JOIN ai_analyses a ON a.incident_id = i.id
                LEFT JOIN approvals ap ON ap.incident_id = i.id
                ORDER BY i.id DESC
                LIMIT 6
                """
            ).fetchall()
        )

        pending_approvals_list = rows_to_dicts(
            conn.execute(
                """
                SELECT i.id AS incident_id, i.website_name, i.website_url, i.error_type,
                       i.detected_at, ra.action_name, ai.recommended_action, ai.severity
                FROM approvals ap
                JOIN incidents i ON i.id = ap.incident_id
                JOIN recovery_actions ra ON ra.id = ap.recovery_action_id
                LEFT JOIN ai_analyses ai ON ai.incident_id = i.id
                WHERE ap.decision = 'pending'
                ORDER BY i.id DESC
                LIMIT 5
                """
            ).fetchall()
        )

    return jsonify(
        {
            "kpis": {
                "total_websites": total_websites,
                "healthy_websites": healthy_websites,
                "error_websites": error_websites,
                "pending_approvals": int(pending_approvals_row["cnt"]) if pending_approvals_row else 0,
                "total_incidents": int(total_incidents_row["cnt"]) if total_incidents_row else 0,
                "successful_recoveries": int(successful_recoveries_row["cnt"]) if successful_recoveries_row else 0,
            },
            "charts": {
                "health_distribution": {
                    "healthy": healthy_websites,
                    "down": error_websites,
                    "inactive": inactive_websites,
                    "unknown": unknown_websites,
                },
                "uptime_trends": [
                    {
                        "label": row["checked_at"][11:19] if len(row["checked_at"]) >= 19 else row["checked_at"],
                        "checked_at": row["checked_at"],
                        "website_name": row["website_name"],
                        "response_time_ms": row["response_time_ms"] or 0,
                        "uptime_value": 100 if row["status"] == "healthy" else 0,
                        "status": row["status"],
                    }
                    for row in history_rows
                ],
                "incident_stats": incident_type_rows,
                "recovery_stats": {
                    row["recovery_status"]: row["count"] for row in recovery_status_rows
                },
            },
            "recent_incidents": recent_incidents,
            "pending_approvals": pending_approvals_list,
        }
    ), 200


# ---------------------------------------------------------------------------
# Website Registration & Monitoring API
# ---------------------------------------------------------------------------


@bp.route("/api/websites", methods=["GET"])
def api_list_websites():
    db_path = _db_path()
    with db_session(db_path) as conn:
        rows = conn.execute("SELECT * FROM websites ORDER BY id DESC").fetchall()
    return jsonify({"websites": rows_to_dicts(rows)}), 200


@bp.route("/api/websites", methods=["POST"])
def api_create_website():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    name = str(payload.get("name", "")).strip()
    url_raw = str(payload.get("url", "")).strip()
    if not name or len(name) > 120:
        return jsonify({"error": "Website name is required (1-120 characters)."}), 400

    demo_url = _cfg("DEMO_SERVICE_URL", "http://127.0.0.1:5050")
    ok_url, url_or_err = validate_monitored_url(url_raw, demo_service_url=demo_url)
    if not ok_url:
        return jsonify({"error": url_or_err}), 400

    db_path = _db_path()
    m_settings = _get_monitoring_settings(db_path)
    try:
        interval = int(payload.get("check_interval", m_settings["default_interval"]))
    except (TypeError, ValueError):
        return jsonify({"error": "check_interval must be an integer."}), 400
    if interval < 5 or interval > 3600:
        return jsonify({"error": "check_interval must be between 5 and 3600 seconds."}), 400

    is_enabled = 1 if bool(payload.get("is_enabled", True)) else 0
    initial_status = "unknown" if is_enabled else "inactive"
    now = utc_now_iso()

    try:
        with db_session(db_path) as conn:
            cur = conn.execute(
                """
                INSERT INTO websites (
                    name, url, is_enabled, check_interval, status, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (name, url_or_err, is_enabled, interval, initial_status, now, now),
            )
            site_id = cur.lastrowid
            site = row_to_dict(
                conn.execute("SELECT * FROM websites WHERE id = ?", (site_id,)).fetchone()
            )
    except sqlite3.IntegrityError:
        return jsonify({"error": "A website with this URL is already registered."}), 409

    # Run an immediate initial check if requested and enabled
    if is_enabled and payload.get("check_now", True):
        run_website_check(
            db_path=db_path,
            website_id=site_id,
            timeout=int(m_settings["request_timeout"]),
            api_key=_cfg("ADAPTION_API_KEY"),
            model=_cfg("ADAPTION_MODEL", "qwen3.5-397b"),
            demo_service_url=demo_url,
            async_ai=not bool(current_app.config.get("TESTING", False)),
        )
        with db_session(db_path) as conn:
            site = row_to_dict(
                conn.execute("SELECT * FROM websites WHERE id = ?", (site_id,)).fetchone()
            )

    return jsonify({"website": site, "message": "Website registered successfully."}), 201


@bp.route("/api/websites/<int:website_id>", methods=["GET"])
def api_get_website(website_id: int):
    db_path = _db_path()
    with db_session(db_path) as conn:
        site = row_to_dict(
            conn.execute("SELECT * FROM websites WHERE id = ?", (website_id,)).fetchone()
        )
        if not site:
            return jsonify({"error": "Website not found."}), 404
        history = rows_to_dicts(
            conn.execute(
                "SELECT * FROM monitoring_history WHERE website_id = ? ORDER BY id DESC LIMIT 25",
                (website_id,),
            ).fetchall()
        )
    return jsonify({"website": site, "history": history}), 200


@bp.route("/api/websites/<int:website_id>", methods=["PUT"])
def api_update_website(website_id: int):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    db_path = _db_path()
    with db_session(db_path) as conn:
        existing = row_to_dict(
            conn.execute("SELECT * FROM websites WHERE id = ?", (website_id,)).fetchone()
        )
        if not existing:
            return jsonify({"error": "Website not found."}), 404

    name = str(payload.get("name", existing["name"])).strip()
    if not name or len(name) > 120:
        return jsonify({"error": "Website name is required (1-120 characters)."}), 400

    demo_url = _cfg("DEMO_SERVICE_URL", "http://127.0.0.1:5050")
    url_raw = str(payload.get("url", existing["url"])).strip()
    ok_url, url_or_err = validate_monitored_url(url_raw, demo_service_url=demo_url)
    if not ok_url:
        return jsonify({"error": url_or_err}), 400

    try:
        interval = int(payload.get("check_interval", existing["check_interval"]))
    except (TypeError, ValueError):
        return jsonify({"error": "check_interval must be an integer."}), 400
    if interval < 5 or interval > 3600:
        return jsonify({"error": "check_interval must be between 5 and 3600 seconds."}), 400

    is_enabled = 1 if bool(payload.get("is_enabled", existing["is_enabled"])) else 0
    new_status = existing["status"]
    if not is_enabled:
        new_status = "inactive"
    elif existing["status"] == "inactive":
        new_status = "unknown"

    now = utc_now_iso()
    try:
        with db_session(db_path) as conn:
            conn.execute(
                """
                UPDATE websites
                SET name = ?, url = ?, check_interval = ?, is_enabled = ?,
                    status = ?, updated_at = ?
                WHERE id = ?
                """,
                (name, url_or_err, interval, is_enabled, new_status, now, website_id),
            )
            updated = row_to_dict(
                conn.execute("SELECT * FROM websites WHERE id = ?", (website_id,)).fetchone()
            )
    except sqlite3.IntegrityError:
        return jsonify({"error": "Another website already uses this URL."}), 409

    return jsonify({"website": updated, "message": "Website updated successfully."}), 200


@bp.route("/api/websites/<int:website_id>", methods=["DELETE"])
def api_delete_website(website_id: int):
    db_path = _db_path()
    with db_session(db_path) as conn:
        cur = conn.execute("DELETE FROM websites WHERE id = ?", (website_id,))
        if cur.rowcount == 0:
            return jsonify({"error": "Website not found."}), 404
    return jsonify({"message": "Website removed successfully."}), 200


@bp.route("/api/websites/<int:website_id>/check", methods=["POST"])
def api_check_website_now(website_id: int):
    db_path = _db_path()
    m_settings = _get_monitoring_settings(db_path)
    result = run_website_check(
        db_path=db_path,
        website_id=website_id,
        timeout=int(m_settings["request_timeout"]),
        api_key=_cfg("ADAPTION_API_KEY"),
        model=_cfg("ADAPTION_MODEL", "qwen3.5-397b"),
        demo_service_url=_cfg("DEMO_SERVICE_URL", "http://127.0.0.1:5050"),
        async_ai=False,
    )
    if result is None:
        return jsonify({"error": "Website not found."}), 404
    with db_session(db_path) as conn:
        site = row_to_dict(
            conn.execute("SELECT * FROM websites WHERE id = ?", (website_id,)).fetchone()
        )
    return jsonify({"website": site, "check": result}), 200


@bp.route("/api/monitoring/status", methods=["GET"])
def api_monitoring_status():
    db_path = _db_path()
    m_settings = _get_monitoring_settings(db_path)
    scheduler = current_app.extensions.get("monitoring_scheduler")
    with db_session(db_path) as conn:
        enabled_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM websites WHERE is_enabled = 1"
        ).fetchone()
    return jsonify(
        {
            "scheduler_running": bool(scheduler and scheduler.is_running()),
            "enabled_websites": int(enabled_row["cnt"]) if enabled_row else 0,
            "settings": m_settings,
        }
    ), 200


@bp.route("/api/monitoring/check-all", methods=["POST"])
def api_check_all_websites():
    db_path = _db_path()
    m_settings = _get_monitoring_settings(db_path)
    with db_session(db_path) as conn:
        sites = rows_to_dicts(
            conn.execute("SELECT id FROM websites WHERE is_enabled = 1").fetchall()
        )
    results = []
    for site in sites:
        res = run_website_check(
            db_path=db_path,
            website_id=site["id"],
            timeout=int(m_settings["request_timeout"]),
            api_key=_cfg("ADAPTION_API_KEY"),
            model=_cfg("ADAPTION_MODEL", "qwen3.5-397b"),
            demo_service_url=_cfg("DEMO_SERVICE_URL", "http://127.0.0.1:5050"),
            async_ai=False,
        )
        if res:
            results.append(res)
    return jsonify({"checked_count": len(results), "results": results}), 200


# ---------------------------------------------------------------------------
# Incidents & History API
# ---------------------------------------------------------------------------


@bp.route("/api/incidents", methods=["GET"])
def api_list_incidents():
    db_path = _db_path()
    search = request.args.get("search", "").strip()
    recovery_status = request.args.get("recovery_status", "").strip()
    ai_status = request.args.get("ai_status", "").strip()
    error_type = request.args.get("error_type", "").strip()
    website_id = request.args.get("website_id", "").strip()
    date_from = request.args.get("date_from", "").strip()
    date_to = request.args.get("date_to", "").strip()
    sort_by = request.args.get("sort_by", "detected_at")
    sort_dir = request.args.get("sort_dir", "desc").lower()

    allowed_sorts = {
        "id": "i.id",
        "detected_at": "i.detected_at",
        "website_name": "i.website_name",
        "error_type": "i.error_type",
        "recovery_status": "i.recovery_status",
    }
    order_col = allowed_sorts.get(sort_by, "i.id")
    order_dir = "ASC" if sort_dir == "asc" else "DESC"

    clauses: list[str] = ["1=1"]
    params: list[Any] = []
    if search:
        like = f"%{search}%"
        clauses.append(
            "(i.website_name LIKE ? OR i.error_type LIKE ? OR i.error_description LIKE ? OR COALESCE(ai.root_cause, '') LIKE ?)"
        )
        params.extend([like, like, like, like])
    if recovery_status:
        clauses.append("i.recovery_status = ?")
        params.append(recovery_status)
    if ai_status:
        clauses.append("i.ai_analysis_status = ?")
        params.append(ai_status)
    if error_type:
        clauses.append("i.error_type = ?")
        params.append(error_type)
    if website_id.isdigit():
        clauses.append("i.website_id = ?")
        params.append(int(website_id))
    if date_from:
        clauses.append("i.detected_at >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("i.detected_at <= ?")
        params.append(date_to + "T23:59:59Z" if len(date_to) == 10 else date_to)

    sql = f"""
        SELECT
            i.*,
            ai.status AS ai_status_detail,
            ai.root_cause,
            ai.simple_explanation,
            ai.recommended_action,
            ai.recommendation_reason,
            ai.severity,
            ai.verification_steps,
            ai.error_message AS ai_error_message,
            ap.decision AS approval_decision,
            ap.decided_by,
            ap.decided_at,
            ra.id AS recovery_action_id,
            ra.action_name,
            ra.status AS recovery_action_status,
            ra.verification_result,
            ra.verification_http_status,
            ra.verification_checked_at
        FROM incidents i
        LEFT JOIN ai_analyses ai ON ai.incident_id = i.id
        LEFT JOIN approvals ap ON ap.incident_id = i.id
        LEFT JOIN recovery_actions ra ON ra.incident_id = i.id
        WHERE {' AND '.join(clauses)}
        ORDER BY {order_col} {order_dir}
    """
    with db_session(db_path) as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
    return jsonify({"incidents": rows_to_dicts(rows)}), 200


@bp.route("/api/incidents/<int:incident_id>", methods=["GET"])
def api_get_incident(incident_id: int):
    db_path = _db_path()
    with db_session(db_path) as conn:
        incident = row_to_dict(
            conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
        )
        if not incident:
            return jsonify({"error": "Incident not found."}), 404
        analysis = row_to_dict(
            conn.execute("SELECT * FROM ai_analyses WHERE incident_id = ?", (incident_id,)).fetchone()
        )
        recovery = row_to_dict(
            conn.execute(
                "SELECT * FROM recovery_actions WHERE incident_id = ? ORDER BY id DESC LIMIT 1",
                (incident_id,),
            ).fetchone()
        )
        approval = row_to_dict(
            conn.execute("SELECT * FROM approvals WHERE incident_id = ?", (incident_id,)).fetchone()
        )
    return jsonify(
        {
            "incident": incident,
            "ai_analysis": analysis,
            "recovery_action": recovery,
            "approval": approval,
        }
    ), 200


@bp.route("/api/incidents/<int:incident_id>/analyze", methods=["POST"])
def api_analyze_incident(incident_id: int):
    db_path = _db_path()
    result = analyze_incident(
        db_path=db_path,
        incident_id=incident_id,
        api_key=_cfg("ADAPTION_API_KEY"),
        model=_cfg("ADAPTION_MODEL", "qwen3.5-397b"),
        demo_service_url=_cfg("DEMO_SERVICE_URL", "http://127.0.0.1:5050"),
    )
    status_code = 200 if result.get("status") == "completed" else 503 if result.get("status") == "not_configured" else 502
    if "not found" in str(result.get("error_message", "")).lower():
        status_code = 404
    return jsonify({"ai_analysis": result}), status_code


@bp.route("/api/history", methods=["GET"])
def api_incident_history():
    return api_list_incidents()


# ---------------------------------------------------------------------------
# Adaption AI & Voice Assistant API
# ---------------------------------------------------------------------------


@bp.route("/api/ai/status", methods=["GET"])
def api_ai_status():
    api_key = _cfg("ADAPTION_API_KEY", "")
    model = _cfg("ADAPTION_MODEL", "qwen3.5-397b")
    configured = is_api_key_configured(api_key)
    return jsonify(
        {
            "provider": "Adaption Labs",
            "model": model,
            "configured": configured,
            "status": "configured" if configured else "not_configured",
        }
    ), 200


@bp.route("/api/ai/test", methods=["POST"])
def api_ai_test():
    result = test_adaption_connectivity(
        api_key=_cfg("ADAPTION_API_KEY"),
        model=_cfg("ADAPTION_MODEL", "qwen3.5-397b"),
    )
    return jsonify(result), 200 if result["connected"] else 503


@bp.route("/api/assistant/chat", methods=["POST"])
def api_assistant_chat():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400
    message = str(payload.get("message", "")).strip()
    if not message:
        return jsonify({"error": "Message cannot be empty."}), 400
    if len(message) > 2000:
        return jsonify({"error": "Message is too long (max 2000 characters)."}), 400

    input_mode = str(payload.get("input_mode", "text")).strip().lower()
    result = process_assistant_message(
        db_path=_db_path(),
        message=message,
        input_mode=input_mode,
        api_key=_cfg("ADAPTION_API_KEY"),
        model=_cfg("ADAPTION_MODEL", "qwen3.5-397b"),
    )
    if result.get("error"):
        return jsonify(result), 403
    return jsonify(result), 200


@bp.route("/api/assistant/history", methods=["GET"])
def api_assistant_history():
    return jsonify({"messages": get_chat_history(_db_path())}), 200


@bp.route("/api/assistant/history", methods=["DELETE"])
def api_clear_assistant_history():
    deleted = clear_chat_history(_db_path())
    return jsonify({"deleted": deleted, "message": "Conversation history cleared."}), 200


@bp.route("/api/voice/settings", methods=["GET"])
def api_get_voice_settings():
    return jsonify({"voice_settings": get_voice_settings(_db_path())}), 200


@bp.route("/api/voice/settings", methods=["PUT"])
def api_update_voice_settings():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400
    updated = update_voice_settings(_db_path(), payload)
    return jsonify({"voice_settings": updated, "message": "Voice settings updated."}), 200


# ---------------------------------------------------------------------------
# Notifications API
# ---------------------------------------------------------------------------


@bp.route("/api/notifications", methods=["GET"])
def api_list_notifications():
    unread_only = request.args.get("unread_only", "false").lower() == "true"
    return jsonify(list_notifications(_db_path(), unread_only=unread_only)), 200


@bp.route("/api/notifications/<int:notification_id>/read", methods=["POST"])
def api_mark_notification_read(notification_id: int):
    updated = mark_notification_read(_db_path(), notification_id)
    if not updated:
        return jsonify({"error": "Notification not found."}), 404
    return jsonify({"message": "Notification marked as read."}), 200


@bp.route("/api/notifications/read-all", methods=["POST"])
def api_mark_all_notifications_read():
    count = mark_all_notifications_read(_db_path())
    return jsonify({"updated": count, "message": "All notifications marked as read."}), 200


@bp.route("/api/notifications", methods=["DELETE"])
def api_clear_notifications():
    count = clear_notifications(_db_path())
    return jsonify({"deleted": count, "message": "Notifications cleared."}), 200


# ---------------------------------------------------------------------------
# Developer Approval & Authorized Recovery API
# ---------------------------------------------------------------------------


@bp.route("/api/recovery/queue", methods=["GET"])
def api_recovery_queue():
    return jsonify({"recoveries": list_recovery_queue(_db_path())}), 200


@bp.route("/api/recovery/<int:incident_id>/approve", methods=["POST"])
def api_approve_recovery(incident_id: int):
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    decided_by = str(payload.get("decided_by", "Developer"))
    decision_note = str(payload.get("decision_note", ""))
    source = str(payload.get("source", "ui"))

    db_path = _db_path()
    ok, code, result = approve_recovery(
        db_path=db_path,
        incident_id=incident_id,
        decided_by=decided_by,
        decision_note=decision_note,
        source=source,
    )
    if not ok:
        return jsonify(result), code

    # Optionally execute immediately if requested by the developer's explicit approval button click
    if payload.get("execute_immediately", True):
        m_settings = _get_monitoring_settings(db_path)
        exec_ok, exec_code, exec_result = execute_authorized_recovery(
            db_path=db_path,
            incident_id=incident_id,
            demo_service_url=_cfg("DEMO_SERVICE_URL", "http://127.0.0.1:5050"),
            demo_recovery_token=_cfg("DEMO_RECOVERY_TOKEN", "sentinel_demo_recovery_token"),
            timeout=int(m_settings["request_timeout"]),
            source=source,
        )
        return jsonify({**result, "execution": exec_result, "execution_ok": exec_ok}), (
            200 if exec_ok else exec_code
        )

    return jsonify(result), 200


@bp.route("/api/recovery/<int:incident_id>/reject", methods=["POST"])
def api_reject_recovery(incident_id: int):
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400
    decided_by = str(payload.get("decided_by", "Developer"))
    decision_note = str(payload.get("decision_note", ""))
    ok, code, result = reject_recovery(
        db_path=_db_path(),
        incident_id=incident_id,
        decided_by=decided_by,
        decision_note=decision_note,
    )
    return jsonify(result), code


@bp.route("/api/recovery/<int:incident_id>/execute", methods=["POST"])
def api_execute_recovery(incident_id: int):
    payload = request.get_json(silent=True) or {}
    source = str(payload.get("source", "ui")) if isinstance(payload, dict) else "ui"
    db_path = _db_path()
    m_settings = _get_monitoring_settings(db_path)
    ok, code, result = execute_authorized_recovery(
        db_path=db_path,
        incident_id=incident_id,
        demo_service_url=_cfg("DEMO_SERVICE_URL", "http://127.0.0.1:5050"),
        demo_recovery_token=_cfg("DEMO_RECOVERY_TOKEN", "sentinel_demo_recovery_token"),
        timeout=int(m_settings["request_timeout"]),
        source=source,
    )
    return jsonify(result), code


@bp.route("/api/recovery/<int:incident_id>/verify", methods=["POST"])
def api_verify_recovery(incident_id: int):
    db_path = _db_path()
    m_settings = _get_monitoring_settings(db_path)
    with db_session(db_path) as conn:
        incident = row_to_dict(
            conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
        )
        action = row_to_dict(
            conn.execute(
                "SELECT * FROM recovery_actions WHERE incident_id = ? ORDER BY id DESC LIMIT 1",
                (incident_id,),
            ).fetchone()
        )
    if not incident or not action:
        return jsonify({"error": "Incident or recovery action not found."}), 404

    ok, code, result = verify_recovery(
        db_path=db_path,
        incident_id=incident_id,
        action_id=action["id"],
        website_id=incident["website_id"],
        website_name=incident["website_name"],
        website_url=incident["website_url"],
        timeout=int(m_settings["request_timeout"]),
    )
    return jsonify(result), code


# ---------------------------------------------------------------------------
# Settings API
# ---------------------------------------------------------------------------


@bp.route("/api/settings", methods=["GET"])
def api_get_settings():
    db_path = _db_path()
    m_settings = _get_monitoring_settings(db_path)
    v_settings = get_voice_settings(db_path)
    api_key = _cfg("ADAPTION_API_KEY", "")
    scheduler = current_app.extensions.get("monitoring_scheduler")

    db_ok = False
    try:
        with db_session(db_path) as conn:
            conn.execute("SELECT 1").fetchone()
            db_ok = True
    except sqlite3.Error:
        db_ok = False

    return jsonify(
        {
            "ai": {
                "provider": "Adaption Labs",
                "model": _cfg("ADAPTION_MODEL", "qwen3.5-397b"),
                "configured": is_api_key_configured(api_key),
            },
            "monitoring": m_settings,
            "voice": v_settings,
            "application": {
                "name": _cfg("APP_NAME", "SENTINEL AI"),
                "version": _cfg("APP_VERSION", "1.0.0"),
                "database_status": "connected" if db_ok else "error",
                "scheduler_status": "running" if (scheduler and scheduler.is_running()) else "stopped",
                "demo_service_url": _cfg("DEMO_SERVICE_URL", "http://127.0.0.1:5050"),
            },
        }
    ), 200


@bp.route("/api/settings/monitoring", methods=["PUT"])
def api_update_monitoring_settings():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    db_path = _db_path()
    current = _get_monitoring_settings(db_path)
    try:
        default_interval = int(payload.get("default_interval", current["default_interval"]))
        request_timeout = int(payload.get("request_timeout", current["request_timeout"]))
    except (TypeError, ValueError):
        return jsonify({"error": "Interval and timeout must be integers."}), 400

    if default_interval < 5 or default_interval > 3600:
        return jsonify({"error": "default_interval must be between 5 and 3600 seconds."}), 400
    if request_timeout < 1 or request_timeout > 60:
        return jsonify({"error": "request_timeout must be between 1 and 60 seconds."}), 400

    monitoring_enabled = (
        1 if bool(payload.get("monitoring_enabled", current["monitoring_enabled"])) else 0
    )
    now = utc_now_iso()

    with db_session(db_path) as conn:
        conn.execute(
            """
            UPDATE monitoring_settings
            SET default_interval = ?, request_timeout = ?, monitoring_enabled = ?, updated_at = ?
            WHERE id = 1
            """,
            (default_interval, request_timeout, monitoring_enabled, now),
        )
    return jsonify(
        {
            "monitoring": _get_monitoring_settings(db_path),
            "message": "Monitoring settings updated.",
        }
    ), 200


# ---------------------------------------------------------------------------
# Local Demo Environment Control Endpoints
# ---------------------------------------------------------------------------


@bp.route("/api/demo/status", methods=["GET"])
def api_demo_status():
    demo_url = _cfg("DEMO_SERVICE_URL", "http://127.0.0.1:5050").rstrip("/")
    try:
        resp = requests.get(f"{demo_url}/demo/state", timeout=3)
        data = resp.json()
        return jsonify({"reachable": True, "demo_url": demo_url, **data}), 200
    except Exception as exc:
        return jsonify(
            {
                "reachable": False,
                "demo_url": demo_url,
                "error": f"Demo app is not reachable at {demo_url}: {exc}",
            }
        ), 200


@bp.route("/api/demo/register", methods=["POST"])
def api_demo_register():
    demo_url = _cfg("DEMO_SERVICE_URL", "http://127.0.0.1:5050").rstrip("/")
    db_path = _db_path()
    now = utc_now_iso()
    with db_session(db_path) as conn:
        existing = row_to_dict(
            conn.execute("SELECT * FROM websites WHERE url = ?", (demo_url,)).fetchone()
        )
        if existing:
            return jsonify({"website": existing, "message": "Demo website is already registered."}), 200
        cur = conn.execute(
            """
            INSERT INTO websites (
                name, url, is_enabled, check_interval, status, created_at, updated_at
            )
            VALUES (?, ?, 1, 10, 'unknown', ?, ?)
            """,
            ("Local Demo Service", demo_url, now, now),
        )
        site_id = cur.lastrowid

    m_settings = _get_monitoring_settings(db_path)
    run_website_check(
        db_path=db_path,
        website_id=site_id,
        timeout=int(m_settings["request_timeout"]),
        api_key=_cfg("ADAPTION_API_KEY"),
        model=_cfg("ADAPTION_MODEL", "qwen3.5-397b"),
        demo_service_url=demo_url,
        async_ai=False,
    )
    with db_session(db_path) as conn:
        site = row_to_dict(
            conn.execute("SELECT * FROM websites WHERE id = ?", (site_id,)).fetchone()
        )
    return jsonify({"website": site, "message": "Local demo website registered and checked."}), 201


@bp.route("/api/demo/fail", methods=["POST"])
def api_demo_fail():
    demo_url = _cfg("DEMO_SERVICE_URL", "http://127.0.0.1:5050").rstrip("/")
    payload = request.get_json(silent=True) or {}
    try:
        resp = requests.post(f"{demo_url}/demo/fail", json=payload, timeout=4)
        data = resp.json()
    except Exception as exc:
        return jsonify({"error": f"Could not reach demo app at {demo_url}: {exc}"}), 503

    # Trigger an immediate check on registered demo site(s) if present
    db_path = _db_path()
    m_settings = _get_monitoring_settings(db_path)
    with db_session(db_path) as conn:
        sites = rows_to_dicts(conn.execute("SELECT id, url FROM websites WHERE is_enabled = 1").fetchall())
    for site in sites:
        if is_authorized_demo_url(site["url"], demo_url):
            run_website_check(
                db_path=db_path,
                website_id=site["id"],
                timeout=int(m_settings["request_timeout"]),
                api_key=_cfg("ADAPTION_API_KEY"),
                model=_cfg("ADAPTION_MODEL", "qwen3.5-397b"),
                demo_service_url=demo_url,
                async_ai=True,
            )

    return jsonify(data), 200


@bp.route("/api/demo/recover", methods=["POST"])
def api_demo_recover():
    """Enforce approval workflow before recovering the demo service."""
    payload = request.get_json(silent=True) or {}
    incident_id = payload.get("incident_id")
    if not incident_id:
        return jsonify(
            {
                "error": "incident_id is required. Recovery must be approved by a developer on an active incident."
            }
        ), 400
    try:
        inc_id = int(incident_id)
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid incident_id."}), 400

    db_path = _db_path()
    m_settings = _get_monitoring_settings(db_path)
    ok, code, result = execute_authorized_recovery(
        db_path=db_path,
        incident_id=inc_id,
        demo_service_url=_cfg("DEMO_SERVICE_URL", "http://127.0.0.1:5050"),
        demo_recovery_token=_cfg("DEMO_RECOVERY_TOKEN", "sentinel_demo_recovery_token"),
        timeout=int(m_settings["request_timeout"]),
        source=str(payload.get("source", "ui")),
    )
    return jsonify(result), code
