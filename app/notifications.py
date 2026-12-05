"""Notification management and spoken alert event creation for SENTINEL AI."""

import sqlite3
from typing import Any, Optional

from app.database import db_session, row_to_dict, rows_to_dicts, utc_now_iso


def create_notification(
    db_path: str,
    event_type: str,
    title: str,
    message: str,
    severity: str = "info",
    incident_id: Optional[int] = None,
    website_id: Optional[int] = None,
    should_speak: bool = False,
    speech_text: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """Persist a notification record in SQLite and return it."""
    now = utc_now_iso()
    try:
        with db_session(db_path) as conn:
            cursor = conn.execute(
                """
                INSERT INTO notifications (
                    incident_id, website_id, event_type, severity,
                    title, message, is_read, should_speak, speech_text, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (
                    incident_id,
                    website_id,
                    event_type,
                    severity,
                    title,
                    message,
                    1 if should_speak else 0,
                    speech_text or message,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM notifications WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
            return row_to_dict(row)
    except sqlite3.Error:
        return None


def list_notifications(
    db_path: str, limit: int = 50, unread_only: bool = False
) -> dict[str, Any]:
    """Return notifications and unread count."""
    with db_session(db_path) as conn:
        if unread_only:
            rows = conn.execute(
                "SELECT * FROM notifications WHERE is_read = 0 ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM notifications ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        unread_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM notifications WHERE is_read = 0"
        ).fetchone()
        return {
            "notifications": rows_to_dicts(rows),
            "unread_count": int(unread_row["cnt"]) if unread_row else 0,
        }


def mark_notification_read(db_path: str, notification_id: int) -> bool:
    """Mark a single notification as read."""
    with db_session(db_path) as conn:
        cur = conn.execute(
            "UPDATE notifications SET is_read = 1 WHERE id = ?",
            (notification_id,),
        )
        return cur.rowcount > 0


def mark_all_notifications_read(db_path: str) -> int:
    """Mark all unread notifications as read and return updated count."""
    with db_session(db_path) as conn:
        cur = conn.execute("UPDATE notifications SET is_read = 1 WHERE is_read = 0")
        return cur.rowcount


def clear_notifications(db_path: str) -> int:
    """Delete all notifications and return deleted count."""
    with db_session(db_path) as conn:
        cur = conn.execute("DELETE FROM notifications")
        return cur.rowcount
