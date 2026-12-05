"""Adaption Labs AI integration for incident analysis and Sentinel Assistant."""

import json
import re
from typing import Any, Optional

from app.database import db_session, row_to_dict, rows_to_dicts, utc_now_iso
from app.notifications import create_notification

try:
    from adaption import (
        Adaption,
        APIConnectionError,
        APITimeoutError,
        AuthenticationError,
        PermissionDeniedError,
        RateLimitError,
    )
except ImportError:  # pragma: no cover - handled cleanly if SDK unavailable
    Adaption = None  # type: ignore[assignment]
    APIConnectionError = ()  # type: ignore[assignment]
    APITimeoutError = ()  # type: ignore[assignment]
    AuthenticationError = ()  # type: ignore[assignment]
    PermissionDeniedError = ()  # type: ignore[assignment]
    RateLimitError = ()  # type: ignore[assignment]


PLACEHOLDER_KEYS = {
    "",
    "your_adaption_api_key_here",
    "changeme",
    "none",
}


def is_api_key_configured(api_key: Optional[str]) -> bool:
    """Return True if an Adaption API key looks configured (non-empty, non-placeholder)."""
    if not api_key:
        return False
    cleaned = api_key.strip()
    return cleaned.lower() not in PLACEHOLDER_KEYS


def sanitize_error_message(error: Exception, api_key: Optional[str] = None) -> str:
    """Convert an exception into a safe message without leaking credentials."""
    msg = str(error)
    if api_key and api_key.strip():
        msg = msg.replace(api_key.strip(), "[REDACTED]")
    return msg[:500]


def classify_adaption_error(error: Exception, api_key: Optional[str] = None) -> tuple[str, str]:
    """Classify an Adaption SDK exception into (error_code, user_friendly_message)."""
    raw = sanitize_error_message(error, api_key)
    lower = raw.lower()

    if AuthenticationError and isinstance(error, (AuthenticationError, PermissionDeniedError)):
        return "auth_error", "Adaption API authentication failed. Please check your ADAPTION_API_KEY."
    if RateLimitError and isinstance(error, RateLimitError):
        return "quota_error", "Adaption API quota or rate limit exceeded. Please check your Adaption Labs plan."
    if APIConnectionError and isinstance(error, (APIConnectionError, APITimeoutError)):
        return "network_error", f"Network error reaching Adaption Labs API: {raw}"

    if any(tok in lower for tok in ("401", "unauthorized", "invalid api key", "authentication", "forbidden", "403")):
        return "auth_error", "Adaption API authentication failed. Please check your ADAPTION_API_KEY."
    if any(tok in lower for tok in ("429", "quota", "rate limit", "insufficient_quota", "too many requests")):
        return "quota_error", "Adaption API quota or rate limit exceeded. Please check your Adaption Labs plan."
    if any(tok in lower for tok in ("timeout", "timed out", "connection", "network", "dns", "name resolution", "unreachable")):
        return "network_error", f"Network error reaching Adaption Labs API: {raw}"
    return "api_error", f"Adaption Labs API error: {raw}"


def _create_client(api_key: str) -> Any:
    """Instantiate the official Adaption Python SDK client."""
    if Adaption is None:
        raise RuntimeError("The 'adaption' Python SDK is not installed.")
    return Adaption(api_key=api_key.strip())


def test_adaption_connectivity(api_key: Optional[str], model: str = "qwen3.5-397b") -> dict[str, Any]:
    """Verify real connectivity to Adaption Labs using client.responses.create."""
    if not is_api_key_configured(api_key):
        return {
            "configured": False,
            "connected": False,
            "status": "not_configured",
            "model": model,
            "message": "ADAPTION_API_KEY is not configured. Add it to your .env file.",
        }

    try:
        client = _create_client(api_key or "")
        response = client.responses.create(
            model=model,
            instructions="You are a connectivity probe. Reply briefly.",
            input="Reply with OK.",
        )
        reply = getattr(response, "output_text", "") or ""
        return {
            "configured": True,
            "connected": True,
            "status": "connected",
            "model": model,
            "message": f"Connected to Adaption Labs ({model}). Response: {reply.strip()[:80]}",
        }
    except Exception as exc:
        code, message = classify_adaption_error(exc, api_key)
        return {
            "configured": True,
            "connected": False,
            "status": code,
            "model": model,
            "message": message,
        }


def _extract_json_payload(text: str) -> Optional[dict[str, Any]]:
    """Extract a JSON object from model output, including fenced code blocks."""
    if not text:
        return None
    cleaned = text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL | re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    else:
        brace_match = re.search(r"(\{.*\})", cleaned, flags=re.DOTALL)
        if brace_match:
            cleaned = brace_match.group(1).strip()
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


def _normalize_analysis_fields(parsed: Optional[dict[str, Any]], raw_text: str) -> dict[str, str]:
    """Normalize the 6 required AI analysis fields from parsed JSON or raw text."""
    if parsed:
        verification = parsed.get("verification_steps", "")
        if isinstance(verification, list):
            verification = "\n".join(f"- {str(item)}" for item in verification)
        return {
            "root_cause": str(parsed.get("root_cause") or "Unable to determine root cause from response."),
            "simple_explanation": str(parsed.get("simple_explanation") or raw_text[:600]),
            "recommended_action": str(parsed.get("recommended_action") or "Inspect service logs and verify endpoint health."),
            "recommendation_reason": str(parsed.get("recommendation_reason") or "Based on observed HTTP and connection diagnostics."),
            "severity": str(parsed.get("severity") or "high").lower(),
            "verification_steps": str(verification or "Perform a fresh HTTP health check and verify HTTP 200 response."),
        }

    return {
        "root_cause": "See AI diagnostic summary below.",
        "simple_explanation": raw_text.strip()[:1200],
        "recommended_action": "Review the AI explanation and approve authorized recovery if applicable.",
        "recommendation_reason": "Derived from Adaption AI response.",
        "severity": "high",
        "verification_steps": "Run a fresh website health check after recovery.",
    }


def analyze_incident(
    db_path: str,
    incident_id: int,
    api_key: Optional[str],
    model: str = "qwen3.5-397b",
    demo_service_url: str = "http://127.0.0.1:5050",
) -> dict[str, Any]:
    """Send incident diagnostics to Adaption AI and store genuine analysis in SQLite."""
    with db_session(db_path) as conn:
        incident = row_to_dict(
            conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
        )
    if not incident:
        return {"status": "failed", "error_message": f"Incident #{incident_id} not found."}

    now = utc_now_iso()
    if not is_api_key_configured(api_key):
        msg = "Adaption AI is not configured. Set ADAPTION_API_KEY in .env to run real AI analysis."
        _save_analysis_failure(db_path, incident_id, model, "not_configured", msg, now)
        return {"status": "not_configured", "error_message": msg}

    is_demo_target = incident["website_url"].rstrip("/").startswith(demo_service_url.rstrip("/"))
    recovery_scope_note = (
        "This target IS the authorized local demo service, so an authorized service restart recovery action is available upon developer approval."
        if is_demo_target
        else "This target is an external/non-demo service, so automated local recovery is disabled and manual developer intervention is required."
    )

    instructions = (
        "You are SENTINEL AI, a senior Site Reliability Engineer analyzing a website outage. "
        "Respond ONLY with a valid JSON object containing these exact 6 keys: "
        '"root_cause", "simple_explanation", "recommended_action", '
        '"recommendation_reason", "severity", "verification_steps". '
        '"severity" must be one of: "critical", "high", "medium", "low". '
        '"verification_steps" should be a concise bulleted string or list of steps. '
        "Never invent credentials, never suggest arbitrary shell commands on production servers, "
        "and remember that all recovery actions require explicit developer approval."
    )

    prompt = (
        f"Incident ID: {incident['id']}\n"
        f"Website Name: {incident['website_name']}\n"
        f"Website URL: {incident['website_url']}\n"
        f"HTTP Status Code: {incident['http_status_code']}\n"
        f"Error Type: {incident['error_type']}\n"
        f"Error Description: {incident['error_description']}\n"
        f"Response Time (ms): {incident['response_time_ms']}\n"
        f"Detected At: {incident['detected_at']}\n"
        f"Diagnostics JSON: {incident['diagnostics_json']}\n"
        f"Environment Note: {recovery_scope_note}\n"
    )

    try:
        client = _create_client(api_key or "")
        response = client.responses.create(
            model=model,
            instructions=instructions,
            input=prompt,
        )
        raw_text = (getattr(response, "output_text", None) or "").strip()
        if not raw_text:
            raise ValueError("Adaption API returned an empty response.")

        parsed = _extract_json_payload(raw_text)
        fields = _normalize_analysis_fields(parsed, raw_text)

        with db_session(db_path) as conn:
            conn.execute(
                """
                INSERT INTO ai_analyses (
                    incident_id, model_name, status, root_cause, simple_explanation,
                    recommended_action, recommendation_reason, severity, verification_steps,
                    raw_response, error_message, created_at, updated_at
                )
                VALUES (?, ?, 'completed', ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
                ON CONFLICT(incident_id) DO UPDATE SET
                    model_name = excluded.model_name,
                    status = 'completed',
                    root_cause = excluded.root_cause,
                    simple_explanation = excluded.simple_explanation,
                    recommended_action = excluded.recommended_action,
                    recommendation_reason = excluded.recommendation_reason,
                    severity = excluded.severity,
                    verification_steps = excluded.verification_steps,
                    raw_response = excluded.raw_response,
                    error_message = NULL,
                    updated_at = excluded.updated_at
                """,
                (
                    incident_id,
                    model,
                    fields["root_cause"],
                    fields["simple_explanation"],
                    fields["recommended_action"],
                    fields["recommendation_reason"],
                    fields["severity"],
                    fields["verification_steps"],
                    raw_text,
                    now,
                    now,
                ),
            )
            conn.execute(
                "UPDATE incidents SET ai_analysis_status = 'completed' WHERE id = ?",
                (incident_id,),
            )
            conn.execute(
                """
                UPDATE recovery_actions
                SET explanation = ?, expected_result = ?
                WHERE incident_id = ? AND status = 'pending_approval'
                """,
                (
                    fields["recommendation_reason"],
                    fields["verification_steps"],
                    incident_id,
                ),
            )
            saved = row_to_dict(
                conn.execute(
                    "SELECT * FROM ai_analyses WHERE incident_id = ?", (incident_id,)
                ).fetchone()
            )

        create_notification(
            db_path=db_path,
            event_type="ai_analysis_completed",
            severity="info",
            title=f"AI Analysis Completed (Incident #{incident_id})",
            message=f"Adaption AI ({model}) analyzed {incident['website_name']}: {fields['root_cause']}",
            incident_id=incident_id,
            website_id=incident["website_id"],
            should_speak=False,
        )
        return saved or {"status": "completed", **fields}

    except Exception as exc:
        _, friendly_msg = classify_adaption_error(exc, api_key)
        _save_analysis_failure(db_path, incident_id, model, "failed", friendly_msg, now)
        return {"status": "failed", "error_message": friendly_msg}


def _save_analysis_failure(
    db_path: str,
    incident_id: int,
    model: str,
    status: str,
    error_message: str,
    now: str,
) -> None:
    """Persist an honest AI analysis error state in SQLite."""
    with db_session(db_path) as conn:
        conn.execute(
            """
            INSERT INTO ai_analyses (
                incident_id, model_name, status, error_message, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(incident_id) DO UPDATE SET
                model_name = excluded.model_name,
                status = excluded.status,
                error_message = excluded.error_message,
                updated_at = excluded.updated_at
            """,
            (incident_id, model, status, error_message, now, now),
        )
        conn.execute(
            "UPDATE incidents SET ai_analysis_status = ? WHERE id = ?",
            (status, incident_id),
        )


def build_live_monitoring_context(db_path: str) -> str:
    """Build sanitized real-time operational context from SQLite for Sentinel Assistant."""
    with db_session(db_path) as conn:
        websites = rows_to_dicts(
            conn.execute(
                """
                SELECT id, name, url, is_enabled, status, last_http_status,
                       last_response_time_ms, last_error_message, last_checked_at
                FROM websites ORDER BY id ASC
                """
            ).fetchall()
        )
        incidents = rows_to_dicts(
            conn.execute(
                """
                SELECT i.id, i.website_name, i.website_url, i.http_status_code,
                       i.error_type, i.error_description, i.ai_analysis_status,
                       i.recovery_status, i.is_resolved, i.detected_at, i.resolved_at,
                       a.root_cause, a.recommended_action, a.severity
                FROM incidents i
                LEFT JOIN ai_analyses a ON a.incident_id = i.id
                ORDER BY i.id DESC LIMIT 8
                """
            ).fetchall()
        )
        recoveries = rows_to_dicts(
            conn.execute(
                """
                SELECT id, incident_id, action_name, status, verification_result,
                       verification_http_status, completed_at
                FROM recovery_actions ORDER BY id DESC LIMIT 5
                """
            ).fetchall()
        )

    context = {
        "monitored_websites": websites,
        "recent_incidents": incidents,
        "recent_recoveries": recoveries,
    }
    return json.dumps(context, indent=2)


def ask_sentinel_assistant(
    db_path: str,
    user_message: str,
    api_key: Optional[str],
    model: str = "qwen3.5-397b",
    history_limit: int = 10,
) -> dict[str, Any]:
    """Answer developer questions using real monitoring data and Adaption AI."""
    if not is_api_key_configured(api_key):
        return {
            "ok": False,
            "error_type": "not_configured",
            "reply": (
                "Adaption AI is currently not configured. Please set ADAPTION_API_KEY "
                "in your .env file and restart Sentinel AI so I can analyze live monitoring data."
            ),
        }

    live_context = build_live_monitoring_context(db_path)
    with db_session(db_path) as conn:
        past_messages = rows_to_dicts(
            conn.execute(
                "SELECT role, message FROM chat_history ORDER BY id DESC LIMIT ?",
                (history_limit,),
            ).fetchall()
        )
    past_messages.reverse()

    instructions = (
        "You are Sentinel Assistant, an intelligent SRE voice and chat assistant inside SENTINEL AI. "
        "Answer the developer concisely, clearly, and accurately using ONLY the real live monitoring, "
        "incident, AI analysis, and recovery data provided below. "
        "Keep answers natural for both reading and text-to-speech playback (avoid long raw JSON or markdown tables). "
        "CRITICAL SAFETY RULE: You CANNOT approve or execute recovery actions yourself. "
        "If recovery is needed and pending approval, clearly tell the developer to review and click "
        "'APPROVE RECOVERY' in the Recovery Management dashboard. Never expose API keys or secrets.\n\n"
        f"LIVE SYSTEM DATA:\n{live_context}"
    )

    conversation_input: list[dict[str, str]] = []
    for item in past_messages:
        role = "assistant" if item["role"] == "assistant" else "user"
        conversation_input.append({"role": role, "content": item["message"]})
    conversation_input.append({"role": "user", "content": user_message})

    try:
        client = _create_client(api_key or "")
        response = client.responses.create(
            model=model,
            instructions=instructions,
            input=conversation_input,
        )
        reply = (getattr(response, "output_text", None) or "").strip()
        if not reply:
            raise ValueError("Adaption API returned an empty response.")
        return {"ok": True, "reply": reply, "model": model}
    except Exception as exc:
        code, friendly = classify_adaption_error(exc, api_key)
        return {"ok": False, "error_type": code, "reply": friendly}
