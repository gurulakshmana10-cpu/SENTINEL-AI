"""SQLite database initialization and query helpers for SENTINEL AI."""

from contextlib import contextmanager
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
from typing import Any, Iterator, Optional


def utc_now_iso() -> str:
    """Return current UTC timestamp as an ISO-8601 string."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS websites (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    url TEXT NOT NULL UNIQUE,
    is_enabled INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0, 1)),
    check_interval INTEGER NOT NULL DEFAULT 15 CHECK (check_interval >= 5 AND check_interval <= 3600),
    status TEXT NOT NULL DEFAULT 'unknown' CHECK (status IN ('healthy', 'down', 'unknown', 'inactive')),
    last_http_status INTEGER,
    last_response_time_ms REAL,
    last_error_message TEXT,
    last_checked_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS incidents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    website_id INTEGER NOT NULL,
    website_name TEXT NOT NULL,
    website_url TEXT NOT NULL,
    http_status_code INTEGER,
    error_type TEXT NOT NULL,
    error_description TEXT NOT NULL,
    response_time_ms REAL,
    diagnostics_json TEXT,
    ai_analysis_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (ai_analysis_status IN ('pending', 'completed', 'failed', 'not_configured')),
    recovery_status TEXT NOT NULL DEFAULT 'waiting_approval'
        CHECK (recovery_status IN (
            'waiting_approval', 'approved', 'rejected', 'in_progress',
            'recovered', 'failed', 'manual_required'
        )),
    is_resolved INTEGER NOT NULL DEFAULT 0 CHECK (is_resolved IN (0, 1)),
    detected_at TEXT NOT NULL,
    resolved_at TEXT,
    FOREIGN KEY (website_id) REFERENCES websites(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS ai_analyses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id INTEGER NOT NULL UNIQUE,
    model_name TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('completed', 'failed', 'not_configured')),
    root_cause TEXT,
    simple_explanation TEXT,
    recommended_action TEXT,
    recommendation_reason TEXT,
    severity TEXT,
    verification_steps TEXT,
    raw_response TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (incident_id) REFERENCES incidents(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS recovery_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id INTEGER NOT NULL,
    action_name TEXT NOT NULL,
    target_url TEXT NOT NULL,
    explanation TEXT,
    expected_result TEXT,
    status TEXT NOT NULL DEFAULT 'pending_approval'
        CHECK (status IN (
            'pending_approval', 'approved', 'rejected', 'in_progress',
            'succeeded', 'failed', 'blocked'
        )),
    started_at TEXT,
    completed_at TEXT,
    verification_result TEXT,
    verification_http_status INTEGER,
    verification_response_time_ms REAL,
    verification_checked_at TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (incident_id) REFERENCES incidents(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id INTEGER NOT NULL UNIQUE,
    recovery_action_id INTEGER NOT NULL,
    decision TEXT NOT NULL DEFAULT 'pending'
        CHECK (decision IN ('pending', 'approved', 'rejected')),
    decided_by TEXT,
    decision_note TEXT,
    decided_at TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (incident_id) REFERENCES incidents(id) ON DELETE CASCADE,
    FOREIGN KEY (recovery_action_id) REFERENCES recovery_actions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id INTEGER,
    website_id INTEGER,
    event_type TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'info'
        CHECK (severity IN ('info', 'warning', 'error', 'success')),
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    is_read INTEGER NOT NULL DEFAULT 0 CHECK (is_read IN (0, 1)),
    should_speak INTEGER NOT NULL DEFAULT 0 CHECK (should_speak IN (0, 1)),
    speech_text TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (incident_id) REFERENCES incidents(id) ON DELETE SET NULL,
    FOREIGN KEY (website_id) REFERENCES websites(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS voice_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    assistant_enabled INTEGER NOT NULL DEFAULT 1 CHECK (assistant_enabled IN (0, 1)),
    auto_alerts_enabled INTEGER NOT NULL DEFAULT 1 CHECK (auto_alerts_enabled IN (0, 1)),
    speech_rate REAL NOT NULL DEFAULT 1.0 CHECK (speech_rate >= 0.5 AND speech_rate <= 2.0),
    voice_name TEXT NOT NULL DEFAULT '',
    muted INTEGER NOT NULL DEFAULT 0 CHECK (muted IN (0, 1)),
    notification_sound_enabled INTEGER NOT NULL DEFAULT 1 CHECK (notification_sound_enabled IN (0, 1)),
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    message TEXT NOT NULL,
    input_mode TEXT NOT NULL DEFAULT 'text' CHECK (input_mode IN ('text', 'voice')),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS monitoring_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    website_id INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('healthy', 'down')),
    http_status_code INTEGER,
    response_time_ms REAL,
    error_type TEXT,
    error_message TEXT,
    checked_at TEXT NOT NULL,
    FOREIGN KEY (website_id) REFERENCES websites(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS monitoring_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    default_interval INTEGER NOT NULL DEFAULT 15 CHECK (default_interval >= 5 AND default_interval <= 3600),
    request_timeout INTEGER NOT NULL DEFAULT 8 CHECK (request_timeout >= 1 AND request_timeout <= 60),
    monitoring_enabled INTEGER NOT NULL DEFAULT 1 CHECK (monitoring_enabled IN (0, 1)),
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_incidents_website ON incidents(website_id, detected_at DESC);
CREATE INDEX IF NOT EXISTS idx_incidents_resolved ON incidents(is_resolved, recovery_status);
CREATE INDEX IF NOT EXISTS idx_monitoring_history_site ON monitoring_history(website_id, checked_at DESC);
CREATE INDEX IF NOT EXISTS idx_notifications_read ON notifications(is_read, created_at DESC);
"""


def get_connection(db_path: str) -> sqlite3.Connection:
    """Create a configured SQLite connection with row dictionary access."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


@contextmanager
def db_session(db_path: str) -> Iterator[sqlite3.Connection]:
    """Context manager that commits on success, rolls back on error, and closes."""
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: str, default_interval: int = 15, request_timeout: int = 8) -> None:
    """Initialize all SQLite tables and default singleton settings rows."""
    now = utc_now_iso()
    with db_session(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.execute(
            """
            INSERT OR IGNORE INTO voice_settings
            (id, assistant_enabled, auto_alerts_enabled, speech_rate, voice_name, muted, notification_sound_enabled, updated_at)
            VALUES (1, 1, 1, 1.0, '', 0, 1, ?)
            """,
            (now,),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO monitoring_settings
            (id, default_interval, request_timeout, monitoring_enabled, updated_at)
            VALUES (1, ?, ?, 1, ?)
            """,
            (default_interval, request_timeout, now),
        )


def rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    """Convert sqlite3.Row objects to plain dictionaries."""
    return [dict(row) for row in rows]


def row_to_dict(row: Optional[sqlite3.Row]) -> Optional[dict[str, Any]]:
    """Convert an optional sqlite3.Row to a dictionary or None."""
    return dict(row) if row is not None else None
