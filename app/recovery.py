"""Developer approval workflow, authorized demo recovery, and verification."""

from typing import Any, Optional
import requests

from app.database import db_session, row_to_dict, rows_to_dicts, utc_now_iso
from app.monitoring import is_authorized_demo_url, probe_website
from app.notifications import create_notification


def list_recovery_queue(db_path: str) -> list[dict[str, Any]]:
    """Return all recovery actions joined with incident, AI analysis, and approval status."""
    with db_session(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
                ra.*,
                i.website_id,
                i.website_name,
                i.website_url,
                i.http_status_code AS incident_http_status,
                i.error_type,
                i.error_description,
                i.ai_analysis_status,
                i.recovery_status AS incident_recovery_status,
                i.is_resolved,
                i.detected_at,
                a.decision AS approval_decision,
                a.decided_by,
                a.decision_note,
                a.decided_at,
                ai.root_cause AS ai_root_cause,
                ai.simple_explanation AS ai_simple_explanation,
                ai.recommended_action AS ai_recommended_action,
                ai.recommendation_reason AS ai_recommendation_reason,
                ai.severity AS ai_severity,
                ai.verification_steps AS ai_verification_steps
            FROM recovery_actions ra
            JOIN incidents i ON i.id = ra.incident_id
            LEFT JOIN approvals a ON a.recovery_action_id = ra.id
            LEFT JOIN ai_analyses ai ON ai.incident_id = i.id
            ORDER BY ra.id DESC
            """
        ).fetchall()
    return rows_to_dicts(rows)


def get_recovery_context(db_path: str, incident_id: int) -> Optional[dict[str, Any]]:
    """Fetch complete incident, AI analysis, recovery action, and approval data."""
    with db_session(db_path) as conn:
        row = conn.execute(
            """
            SELECT
                ra.*,
                i.website_id,
                i.website_name,
                i.website_url,
                i.http_status_code AS incident_http_status,
                i.error_type,
                i.error_description,
                i.ai_analysis_status,
                i.recovery_status AS incident_recovery_status,
                i.is_resolved,
                i.detected_at,
                a.id AS approval_id,
                a.decision AS approval_decision,
                a.decided_by,
                a.decision_note,
                a.decided_at,
                ai.root_cause AS ai_root_cause,
                ai.recommended_action AS ai_recommended_action,
                ai.recommendation_reason AS ai_recommendation_reason,
                ai.severity AS ai_severity
            FROM recovery_actions ra
            JOIN incidents i ON i.id = ra.incident_id
            LEFT JOIN approvals a ON a.recovery_action_id = ra.id
            LEFT JOIN ai_analyses ai ON ai.incident_id = i.id
            WHERE ra.incident_id = ?
            ORDER BY ra.id DESC LIMIT 1
            """,
            (incident_id,),
        ).fetchone()
    return row_to_dict(row)


def approve_recovery(
    db_path: str,
    incident_id: int,
    decided_by: str = "Developer",
    decision_note: str = "",
    source: str = "ui",
) -> tuple[bool, int, dict[str, Any]]:
    """Record explicit developer approval for an incident's proposed recovery action."""
    if source.lower() in ("voice", "voice_command", "ai", "assistant"):
        return False, 403, {
            "error": "Voice commands and AI assistants are not permitted to approve recovery actions. Explicit UI button approval is required."
        }

    now = utc_now_iso()
    with db_session(db_path) as conn:
        incident = row_to_dict(
            conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
        )
        if not incident:
            return False, 404, {"error": f"Incident #{incident_id} not found."}

        approval = row_to_dict(
            conn.execute(
                "SELECT * FROM approvals WHERE incident_id = ?", (incident_id,)
            ).fetchone()
        )
        if not approval:
            return False, 404, {"error": f"No approval request exists for incident #{incident_id}."}

        if approval["decision"] != "pending":
            return False, 409, {
                "error": f"Approval decision already recorded as '{approval['decision']}'. Duplicate approvals are blocked."
            }

        conn.execute(
            """
            UPDATE approvals
            SET decision = 'approved', decided_by = ?, decision_note = ?, decided_at = ?
            WHERE id = ?
            """,
            (decided_by.strip() or "Developer", decision_note.strip(), now, approval["id"]),
        )
        conn.execute(
            """
            UPDATE recovery_actions
            SET status = 'approved'
            WHERE id = ?
            """,
            (approval["recovery_action_id"],),
        )
        conn.execute(
            """
            UPDATE incidents
            SET recovery_status = 'approved'
            WHERE id = ?
            """,
            (incident_id,),
        )

    return True, 200, {
        "message": f"Recovery approved for incident #{incident_id}.",
        "incident_id": incident_id,
        "decision": "approved",
        "decided_at": now,
    }


def reject_recovery(
    db_path: str,
    incident_id: int,
    decided_by: str = "Developer",
    decision_note: str = "",
) -> tuple[bool, int, dict[str, Any]]:
    """Record developer rejection and permanently block execution for this recovery action."""
    now = utc_now_iso()
    with db_session(db_path) as conn:
        incident = row_to_dict(
            conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
        )
        if not incident:
            return False, 404, {"error": f"Incident #{incident_id} not found."}

        approval = row_to_dict(
            conn.execute(
                "SELECT * FROM approvals WHERE incident_id = ?", (incident_id,)
            ).fetchone()
        )
        if not approval:
            return False, 404, {"error": f"No approval request exists for incident #{incident_id}."}

        if approval["decision"] != "pending":
            return False, 409, {
                "error": f"Approval decision already recorded as '{approval['decision']}'."
            }

        conn.execute(
            """
            UPDATE approvals
            SET decision = 'rejected', decided_by = ?, decision_note = ?, decided_at = ?
            WHERE id = ?
            """,
            (decided_by.strip() or "Developer", decision_note.strip(), now, approval["id"]),
        )
        conn.execute(
            """
            UPDATE recovery_actions
            SET status = 'rejected', error_message = 'Recovery rejected by developer.'
            WHERE id = ?
            """,
            (approval["recovery_action_id"],),
        )
        conn.execute(
            """
            UPDATE incidents
            SET recovery_status = 'rejected'
            WHERE id = ?
            """,
            (incident_id,),
        )

    create_notification(
        db_path=db_path,
        event_type="recovery_rejected",
        severity="info",
        title=f"Recovery Rejected (Incident #{incident_id})",
        message=f"Developer rejected automated recovery for {incident['website_name']}.",
        incident_id=incident_id,
        website_id=incident["website_id"],
        should_speak=False,
    )

    return True, 200, {
        "message": f"Recovery rejected for incident #{incident_id}. No recovery action will execute.",
        "incident_id": incident_id,
        "decision": "rejected",
        "decided_at": now,
    }


def execute_authorized_recovery(
    db_path: str,
    incident_id: int,
    demo_service_url: str,
    demo_recovery_token: str,
    timeout: int = 8,
    source: str = "ui",
) -> tuple[bool, int, dict[str, Any]]:
    """Execute predefined recovery ONLY after backend approval validation & demo scope check."""
    if source.lower() in ("voice", "voice_command", "ai", "assistant"):
        return False, 403, {
            "error": "Voice commands cannot trigger recovery execution."
        }

    with db_session(db_path) as conn:
        incident = row_to_dict(
            conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
        )
        if not incident:
            return False, 404, {"error": f"Incident #{incident_id} not found."}

        approval = row_to_dict(
            conn.execute(
                "SELECT * FROM approvals WHERE incident_id = ?", (incident_id,)
            ).fetchone()
        )
        action = row_to_dict(
            conn.execute(
                "SELECT * FROM recovery_actions WHERE incident_id = ? ORDER BY id DESC LIMIT 1",
                (incident_id,),
            ).fetchone()
        )

    if not approval or not action:
        return False, 404, {"error": "Recovery action or approval record not found."}

    if approval["decision"] != "approved":
        return False, 403, {
            "error": f"Recovery cannot execute without explicit developer approval (current decision: '{approval['decision']}')."
        }

    if action["status"] in ("in_progress", "succeeded"):
        return False, 409, {
            "error": f"Recovery action is already '{action['status']}'."
        }

    # Safety boundary: only the authorized local demo service can be automatically recovered.
    if not is_authorized_demo_url(incident["website_url"], demo_service_url) or action["action_name"] != "restart_demo_service":
        now = utc_now_iso()
        reason = (
            "Automated recovery is restricted strictly to the authorized local demo service. "
            "Manual developer intervention is required for external websites."
        )
        with db_session(db_path) as conn:
            conn.execute(
                """
                UPDATE recovery_actions
                SET status = 'blocked', completed_at = ?, verification_result = 'Manual Intervention Required',
                    error_message = ?
                WHERE id = ?
                """,
                (now, reason, action["id"]),
            )
            conn.execute(
                "UPDATE incidents SET recovery_status = 'manual_required' WHERE id = ?",
                (incident_id,),
            )
        return False, 403, {"error": reason, "recovery_status": "manual_required"}

    started_at = utc_now_iso()
    with db_session(db_path) as conn:
        conn.execute(
            "UPDATE recovery_actions SET status = 'in_progress', started_at = ? WHERE id = ?",
            (started_at, action["id"]),
        )
        conn.execute(
            "UPDATE incidents SET recovery_status = 'in_progress' WHERE id = ?",
            (incident_id,),
        )

    create_notification(
        db_path=db_path,
        event_type="recovery_started",
        severity="info",
        title=f"Recovery Started (Incident #{incident_id})",
        message=f"Authorized recovery action started for {incident['website_name']}.",
        incident_id=incident_id,
        website_id=incident["website_id"],
        should_speak=True,
        speech_text="Recovery has started.",
    )

    # Execute predefined safe local demo recovery endpoint
    recovery_call_error: Optional[str] = None
    try:
        recover_endpoint = f"{demo_service_url.rstrip('/')}/demo/recover"
        resp = requests.post(
            recover_endpoint,
            headers={"X-Sentinel-Recovery-Token": demo_recovery_token},
            json={"incident_id": incident_id, "reason": "Developer approved Sentinel AI recovery"},
            timeout=timeout,
        )
        if resp.status_code >= 400:
            recovery_call_error = f"Demo recovery endpoint returned HTTP {resp.status_code}."
    except requests.exceptions.RequestException as exc:
        recovery_call_error = f"Failed to reach demo recovery endpoint: {exc}"

    # Perform fresh HTTP verification check against the monitored website URL
    return verify_recovery(
        db_path=db_path,
        incident_id=incident_id,
        action_id=action["id"],
        website_id=incident["website_id"],
        website_name=incident["website_name"],
        website_url=incident["website_url"],
        timeout=timeout,
        recovery_call_error=recovery_call_error,
    )


def verify_recovery(
    db_path: str,
    incident_id: int,
    action_id: int,
    website_id: int,
    website_name: str,
    website_url: str,
    timeout: int = 8,
    recovery_call_error: Optional[str] = None,
) -> tuple[bool, int, dict[str, Any]]:
    """Run a fresh HTTP check on the website and record recovery verification outcome."""
    probe = probe_website(website_url, timeout=timeout)
    completed_at = utc_now_iso()
    is_healthy = probe["status"] == "healthy" and recovery_call_error is None

    verification_label = "Recovery Successful" if is_healthy else "Recovery Failed"
    action_status = "succeeded" if is_healthy else "failed"
    incident_rec_status = "recovered" if is_healthy else "failed"

    with db_session(db_path) as conn:
        conn.execute(
            """
            INSERT INTO monitoring_history (
                website_id, status, http_status_code, response_time_ms,
                error_type, error_message, checked_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                website_id,
                probe["status"],
                probe["http_status_code"],
                probe["response_time_ms"],
                probe["error_type"],
                probe["error_description"],
                probe["checked_at"],
            ),
        )
        conn.execute(
            """
            UPDATE websites
            SET status = ?, last_http_status = ?, last_response_time_ms = ?,
                last_error_message = ?, last_checked_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                probe["status"],
                probe["http_status_code"],
                probe["response_time_ms"],
                probe["error_description"],
                probe["checked_at"],
                completed_at,
                website_id,
            ),
        )
        conn.execute(
            """
            UPDATE recovery_actions
            SET status = ?, completed_at = ?, verification_result = ?,
                verification_http_status = ?, verification_response_time_ms = ?,
                verification_checked_at = ?, error_message = ?
            WHERE id = ?
            """,
            (
                action_status,
                completed_at,
                verification_label,
                probe["http_status_code"],
                probe["response_time_ms"],
                probe["checked_at"],
                recovery_call_error or probe["error_description"],
                action_id,
            ),
        )
        conn.execute(
            """
            UPDATE incidents
            SET recovery_status = ?,
                is_resolved = ?,
                resolved_at = ?
            WHERE id = ?
            """,
            (
                incident_rec_status,
                1 if is_healthy else 0,
                completed_at if is_healthy else None,
                incident_id,
            ),
        )

    if is_healthy:
        create_notification(
            db_path=db_path,
            event_type="recovery_succeeded",
            severity="success",
            title=f"Recovery Successful ({website_name})",
            message=(
                f"{website_name} recovered and passed verification "
                f"(HTTP {probe['http_status_code']}, {probe['response_time_ms']} ms)."
            ),
            incident_id=incident_id,
            website_id=website_id,
            should_speak=True,
            speech_text="Recovery successful. Your website is now healthy.",
        )
    else:
        err_detail = recovery_call_error or probe["error_description"] or "Verification check failed."
        create_notification(
            db_path=db_path,
            event_type="recovery_failed",
            severity="error",
            title=f"Recovery Failed ({website_name})",
            message=f"Recovery verification failed for {website_name}: {err_detail}",
            incident_id=incident_id,
            website_id=website_id,
            should_speak=True,
            speech_text="Recovery failed. The website is still unavailable.",
        )

    return is_healthy, 200 if is_healthy else 502, {
        "incident_id": incident_id,
        "recovery_status": incident_rec_status,
        "verification_result": verification_label,
        "verification_http_status": probe["http_status_code"],
        "verification_response_time_ms": probe["response_time_ms"],
        "verification_checked_at": probe["checked_at"],
        "error_message": recovery_call_error or probe["error_description"],
    }
