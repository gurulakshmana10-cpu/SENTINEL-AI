"""Voice settings and Sentinel Assistant chat history management."""

from typing import Any, Optional

from app.ai_analyzer import ask_sentinel_assistant
from app.database import db_session, row_to_dict, rows_to_dicts, utc_now_iso


def get_voice_settings(db_path: str) -> dict[str, Any]:
    """Retrieve persisted voice settings."""
    with db_session(db_path) as conn:
        row = conn.execute("SELECT * FROM voice_settings WHERE id = 1").fetchone()
        return row_to_dict(row) or {
            "id": 1,
            "assistant_enabled": 1,
            "auto_alerts_enabled": 1,
            "speech_rate": 1.0,
            "voice_name": "",
            "muted": 0,
            "notification_sound_enabled": 1,
        }


def update_voice_settings(db_path: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Validate and update persisted voice settings."""
    current = get_voice_settings(db_path)
    assistant_enabled = 1 if bool(payload.get("assistant_enabled", current["assistant_enabled"])) else 0
    auto_alerts_enabled = 1 if bool(payload.get("auto_alerts_enabled", current["auto_alerts_enabled"])) else 0
    muted = 1 if bool(payload.get("muted", current["muted"])) else 0
    notification_sound_enabled = (
        1
        if bool(payload.get("notification_sound_enabled", current["notification_sound_enabled"]))
        else 0
    )

    try:
        speech_rate = float(payload.get("speech_rate", current["speech_rate"]))
    except (TypeError, ValueError):
        speech_rate = float(current["speech_rate"])
    speech_rate = max(0.5, min(2.0, round(speech_rate, 2)))

    voice_name = str(payload.get("voice_name", current.get("voice_name", "")) or "")[:120]
    now = utc_now_iso()

    with db_session(db_path) as conn:
        conn.execute(
            """
            UPDATE voice_settings
            SET assistant_enabled = ?, auto_alerts_enabled = ?, speech_rate = ?,
                voice_name = ?, muted = ?, notification_sound_enabled = ?, updated_at = ?
            WHERE id = 1
            """,
            (
                assistant_enabled,
                auto_alerts_enabled,
                speech_rate,
                voice_name,
                muted,
                notification_sound_enabled,
                now,
            ),
        )
    return get_voice_settings(db_path)


def get_chat_history(db_path: str, limit: int = 100) -> list[dict[str, Any]]:
    """Return stored chat history ordered chronologically."""
    with db_session(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM (SELECT * FROM chat_history ORDER BY id DESC LIMIT ?) ORDER BY id ASC",
            (limit,),
        ).fetchall()
    return rows_to_dicts(rows)


def clear_chat_history(db_path: str) -> int:
    """Clear all chat messages and return deleted row count."""
    with db_session(db_path) as conn:
        cur = conn.execute("DELETE FROM chat_history")
        return cur.rowcount


def process_assistant_message(
    db_path: str,
    message: str,
    input_mode: str,
    api_key: Optional[str],
    model: str,
) -> dict[str, Any]:
    """Persist user message, query Adaption AI with live context, and persist reply."""
    cleaned = message.strip()
    mode = "voice" if input_mode == "voice" else "text"
    settings = get_voice_settings(db_path)

    if not settings.get("assistant_enabled", 1):
        return {
            "ok": False,
            "error": "Sentinel Voice Assistant is currently disabled in Settings.",
        }

    ai_result = ask_sentinel_assistant(
        db_path=db_path,
        user_message=cleaned,
        api_key=api_key,
        model=model,
    )

    user_time = utc_now_iso()
    bot_time = utc_now_iso()
    with db_session(db_path) as conn:
        u_cur = conn.execute(
            "INSERT INTO chat_history (role, message, input_mode, created_at) VALUES ('user', ?, ?, ?)",
            (cleaned, mode, user_time),
        )
        a_cur = conn.execute(
            "INSERT INTO chat_history (role, message, input_mode, created_at) VALUES ('assistant', ?, 'text', ?)",
            (ai_result["reply"], bot_time),
        )
        user_row = row_to_dict(
            conn.execute("SELECT * FROM chat_history WHERE id = ?", (u_cur.lastrowid,)).fetchone()
        )
        bot_row = row_to_dict(
            conn.execute("SELECT * FROM chat_history WHERE id = ?", (a_cur.lastrowid,)).fetchone()
        )

    return {
        "ok": ai_result["ok"],
        "error_type": ai_result.get("error_type"),
        "user_message": user_row,
        "assistant_message": bot_row,
        "reply": ai_result["reply"],
    }
