"""Website validation, HTTP health checks, incident detection, and scheduler."""

from datetime import datetime, timezone
import ipaddress
import json
import socket
import threading
import time
from typing import Any, Optional
from urllib.parse import urlparse

import requests

from app.ai_analyzer import analyze_incident
from app.database import db_session, row_to_dict, rows_to_dicts, utc_now_iso
from app.notifications import create_notification

BLOCKED_HOSTNAMES = {
    "metadata.google.internal",
    "metadata",
    "169.254.169.254",
}


def is_authorized_demo_url(url: str, demo_service_url: str) -> bool:
    """Return True if the URL targets the explicitly configured local demo service."""
    try:
        parsed_target = urlparse(url)
        parsed_demo = urlparse(demo_service_url)
    except ValueError:
        return False

    if parsed_target.scheme not in ("http", "https"):
        return False

    target_host = (parsed_target.hostname or "").lower()
    demo_host = (parsed_demo.hostname or "127.0.0.1").lower()
    target_port = parsed_target.port or (443 if parsed_target.scheme == "https" else 80)
    demo_port = parsed_demo.port or (443 if parsed_demo.scheme == "https" else 80)

    local_aliases = {"127.0.0.1", "localhost"}
    host_matches = target_host == demo_host or (
        target_host in local_aliases and demo_host in local_aliases
    )
    return host_matches and target_port == demo_port


def _is_disallowed_ip(ip_str: str) -> bool:
    """Return True if an IP address is private, loopback, link-local, or reserved."""
    try:
        ip_obj = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_monitored_url(url: str, demo_service_url: str = "http://127.0.0.1:5050") -> tuple[bool, str]:
    """Validate URL format and apply SSRF protections against internal targets."""
    if not url or not isinstance(url, str):
        return False, "Website URL is required."

    cleaned = url.strip()
    if len(cleaned) > 512:
        return False, "Website URL must be 512 characters or fewer."

    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https"):
        return False, "Only http:// and https:// URLs are supported."
    if not parsed.hostname:
        return False, "Website URL must contain a valid hostname."
    if parsed.username or parsed.password:
        return False, "URLs containing embedded credentials are not allowed."

    hostname = parsed.hostname.lower()
    if is_authorized_demo_url(cleaned, demo_service_url):
        return True, cleaned

    if hostname in BLOCKED_HOSTNAMES or hostname == "localhost" or hostname.endswith(".local") or hostname.endswith(".internal"):
        return False, (
            "Internal or metadata hostnames are blocked for security. "
            f"For local testing, use the authorized demo service at {demo_service_url}."
        )

    if _is_disallowed_ip(hostname):
        return False, (
            "Private, loopback, and link-local IP addresses are blocked to prevent SSRF. "
            f"For local testing, use the authorized demo service at {demo_service_url}."
        )

    # Best-effort DNS resolution check when online
    try:
        addr_infos = socket.getaddrinfo(hostname, None)
        for info in addr_infos:
            resolved_ip = info[4][0]
            if _is_disallowed_ip(resolved_ip):
                return False, "Target hostname resolves to a restricted private or loopback IP."
    except socket.gaierror:
        # Allow registration if DNS cannot be resolved right now; monitoring will report DNS failure.
        pass

    return True, cleaned


def _classify_http_failure(status_code: int) -> tuple[str, str]:
    """Map HTTP status codes >= 400 to error types and descriptions."""
    if status_code == 500:
        return "HTTP_500_INTERNAL_SERVER_ERROR", "Server returned HTTP 500 Internal Server Error."
    if status_code == 502:
        return "HTTP_502_BAD_GATEWAY", "Server returned HTTP 502 Bad Gateway."
    if status_code == 503:
        return "HTTP_503_SERVICE_UNAVAILABLE", "Server returned HTTP 503 Service Unavailable."
    if status_code >= 500:
        return f"HTTP_{status_code}_SERVER_ERROR", f"Server returned HTTP {status_code} error."
    return f"HTTP_{status_code}_CLIENT_ERROR", f"Endpoint returned HTTP {status_code}."


def _classify_request_exception(exc: requests.exceptions.RequestException) -> tuple[str, str]:
    """Classify requests exceptions including timeouts, DNS failures, and connection errors."""
    if isinstance(exc, requests.exceptions.Timeout):
        return "REQUEST_TIMEOUT", f"HTTP request timed out: {exc}"
    if isinstance(exc, requests.exceptions.ConnectionError):
        msg = str(exc)
        lower = msg.lower()
        if any(
            hint in lower
            for hint in (
                "nameresolutionerror",
                "getaddrinfo failed",
                "name or service not known",
                "failed to resolve",
                "nodename nor servname",
            )
        ):
            return "DNS_RESOLUTION_FAILURE", f"DNS resolution failed: {msg[:300]}"
        return "CONNECTION_ERROR", f"Connection failed: {msg[:300]}"
    return "REQUEST_ERROR", f"Request failed: {str(exc)[:300]}"


def probe_website(url: str, timeout: int = 8) -> dict[str, Any]:
    """Perform a single HTTP GET probe and return structured health metrics."""
    started = time.perf_counter()
    checked_at = utc_now_iso()
    try:
        resp = requests.get(
            url,
            timeout=timeout,
            allow_redirects=True,
            headers={"User-Agent": "SentinelAI-Monitor/1.0"},
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        if 200 <= resp.status_code < 400:
            return {
                "status": "healthy",
                "http_status_code": resp.status_code,
                "response_time_ms": elapsed_ms,
                "error_type": None,
                "error_description": None,
                "checked_at": checked_at,
                "diagnostics": {
                    "final_url": resp.url,
                    "headers_server": resp.headers.get("Server", ""),
                    "content_length": len(resp.content or b""),
                },
            }
        err_type, err_desc = _classify_http_failure(resp.status_code)
        body_snippet = (resp.text or "")[:300]
        return {
            "status": "down",
            "http_status_code": resp.status_code,
            "response_time_ms": elapsed_ms,
            "error_type": err_type,
            "error_description": err_desc,
            "checked_at": checked_at,
            "diagnostics": {
                "final_url": resp.url,
                "headers_server": resp.headers.get("Server", ""),
                "response_snippet": body_snippet,
            },
        }
    except requests.exceptions.RequestException as exc:
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        err_type, err_desc = _classify_request_exception(exc)
        return {
            "status": "down",
            "http_status_code": None,
            "response_time_ms": elapsed_ms,
            "error_type": err_type,
            "error_description": err_desc,
            "checked_at": checked_at,
            "diagnostics": {
                "exception_class": type(exc).__name__,
                "error_detail": str(exc)[:300],
            },
        }


def run_website_check(
    db_path: str,
    website_id: int,
    timeout: int = 8,
    api_key: Optional[str] = None,
    model: str = "qwen3.5-397b",
    demo_service_url: str = "http://127.0.0.1:5050",
    async_ai: bool = True,
) -> Optional[dict[str, Any]]:
    """Check one website, persist history, manage incident lifecycle, and trigger AI."""
    with db_session(db_path) as conn:
        website = row_to_dict(
            conn.execute("SELECT * FROM websites WHERE id = ?", (website_id,)).fetchone()
        )
    if not website:
        return None

    previous_status = website["status"]
    probe = probe_website(website["url"], timeout=timeout)
    now = probe["checked_at"]
    created_incident_id: Optional[int] = None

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
                now,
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
                now,
                now,
                website_id,
            ),
        )

        open_incident = row_to_dict(
            conn.execute(
                "SELECT * FROM incidents WHERE website_id = ? AND is_resolved = 0 ORDER BY id DESC LIMIT 1",
                (website_id,),
            ).fetchone()
        )

        if probe["status"] == "down":
            if open_incident is None:
                cur = conn.execute(
                    """
                    INSERT INTO incidents (
                        website_id, website_name, website_url, http_status_code,
                        error_type, error_description, response_time_ms,
                        diagnostics_json, ai_analysis_status, recovery_status,
                        is_resolved, detected_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', 'waiting_approval', 0, ?)
                    """,
                    (
                        website_id,
                        website["name"],
                        website["url"],
                        probe["http_status_code"],
                        probe["error_type"],
                        probe["error_description"],
                        probe["response_time_ms"],
                        json.dumps(probe["diagnostics"]),
                        now,
                    ),
                )
                created_incident_id = cur.lastrowid

                is_demo = is_authorized_demo_url(website["url"], demo_service_url)
                action_name = (
                    "restart_demo_service" if is_demo else "manual_intervention_required"
                )
                expected_res = (
                    "Local demo service recovers and returns HTTP 200 healthy status."
                    if is_demo
                    else "External website cannot be restarted automatically; developer manual action required."
                )
                rec_cur = conn.execute(
                    """
                    INSERT INTO recovery_actions (
                        incident_id, action_name, target_url, explanation,
                        expected_result, status, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, 'pending_approval', ?)
                    """,
                    (
                        created_incident_id,
                        action_name,
                        website["url"],
                        "Pending Adaption AI diagnostic explanation.",
                        expected_res,
                        now,
                    ),
                )
                recovery_action_id = rec_cur.lastrowid
                conn.execute(
                    """
                    INSERT INTO approvals (
                        incident_id, recovery_action_id, decision, created_at
                    )
                    VALUES (?, ?, 'pending', ?)
                    """,
                    (created_incident_id, recovery_action_id, now),
                )
        else:
            # Website is healthy; resolve open incident if not currently recovering via recovery flow
            if open_incident and open_incident["recovery_status"] != "in_progress":
                conn.execute(
                    """
                    UPDATE incidents
                    SET is_resolved = 1,
                        resolved_at = ?,
                        recovery_status = CASE
                            WHEN recovery_status IN ('waiting_approval', 'approved') THEN 'recovered'
                            ELSE recovery_status
                        END
                    WHERE id = ?
                    """,
                    (now, open_incident["id"]),
                )

    if probe["status"] == "down" and created_incident_id is not None:
        speech_alert = (
            f"Attention! Sentinel AI has detected a website failure. "
            f"{website['name']} is currently unavailable. "
            f"AI analysis is being prepared. Developer approval is required before recovery."
        )
        create_notification(
            db_path=db_path,
            event_type="website_down",
            severity="error",
            title=f"Website Down: {website['name']}",
            message=f"{website['name']} failed with {probe['error_type']}.",
            incident_id=created_incident_id,
            website_id=website_id,
            should_speak=True,
            speech_text=speech_alert,
        )
        create_notification(
            db_path=db_path,
            event_type="incident_created",
            severity="warning",
            title=f"Incident #{created_incident_id} Created",
            message=f"Automatic incident opened for {website['name']} ({probe['error_description']}).",
            incident_id=created_incident_id,
            website_id=website_id,
            should_speak=False,
        )
        create_notification(
            db_path=db_path,
            event_type="approval_pending",
            severity="warning",
            title=f"Approval Required: Incident #{created_incident_id}",
            message=f"Developer approval is required before any recovery runs for {website['name']}.",
            incident_id=created_incident_id,
            website_id=website_id,
            should_speak=False,
        )

        if async_ai:
            threading.Thread(
                target=analyze_incident,
                args=(db_path, created_incident_id, api_key, model, demo_service_url),
                daemon=True,
            ).start()
        else:
            analyze_incident(db_path, created_incident_id, api_key, model, demo_service_url)

    elif probe["status"] == "healthy" and previous_status == "down":
        create_notification(
            db_path=db_path,
            event_type="website_healthy",
            severity="success",
            title=f"Website Healthy: {website['name']}",
            message=f"{website['name']} is responding normally (HTTP {probe['http_status_code']}).",
            website_id=website_id,
            should_speak=True,
            speech_text=f"Good news. {website['name']} is now healthy and responding normally.",
        )

    return {
        "website_id": website_id,
        "probe": probe,
        "created_incident_id": created_incident_id,
    }


class MonitoringScheduler:
    """Background daemon scheduler that monitors enabled websites at their intervals."""

    def __init__(
        self,
        db_path: str,
        api_key: Optional[str],
        model: str,
        demo_service_url: str,
        tick_seconds: float = 2.0,
    ) -> None:
        self.db_path = db_path
        self.api_key = api_key
        self.model = model
        self.demo_service_url = demo_service_url
        self.tick_seconds = tick_seconds
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._in_flight: set[int] = set()
        self._lock = threading.Lock()

    def start(self) -> None:
        """Start the background monitoring thread if not already running."""
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="SentinelMonitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Signal the background monitoring thread to stop."""
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def is_running(self) -> bool:
        """Return True if the scheduler thread is active."""
        return bool(self._thread and self._thread.is_alive() and not self._stop_event.is_set())

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._tick()
            except Exception:
                # Never allow a transient DB or check issue to kill the scheduler thread.
                pass
            self._stop_event.wait(self.tick_seconds)

    def _tick(self) -> None:
        with db_session(self.db_path) as conn:
            settings = row_to_dict(
                conn.execute("SELECT * FROM monitoring_settings WHERE id = 1").fetchone()
            )
            if not settings or not settings["monitoring_enabled"]:
                return
            timeout = int(settings["request_timeout"])
            websites = rows_to_dicts(
                conn.execute("SELECT * FROM websites WHERE is_enabled = 1").fetchall()
            )

        now_dt = datetime.now(timezone.utc)
        for site in websites:
            site_id = int(site["id"])
            interval = int(site["check_interval"])
            last_checked = site.get("last_checked_at")
            due = False
            if not last_checked:
                due = True
            else:
                try:
                    last_dt = datetime.strptime(last_checked, "%Y-%m-%dT%H:%M:%SZ").replace(
                        tzinfo=timezone.utc
                    )
                    if (now_dt - last_dt).total_seconds() >= interval:
                        due = True
                except ValueError:
                    due = True

            if not due:
                continue

            with self._lock:
                if site_id in self._in_flight:
                    continue
                self._in_flight.add(site_id)

            threading.Thread(
                target=self._check_isolated,
                args=(site_id, timeout),
                daemon=True,
            ).start()

    def _check_isolated(self, website_id: int, timeout: int) -> None:
        try:
            run_website_check(
                db_path=self.db_path,
                website_id=website_id,
                timeout=timeout,
                api_key=self.api_key,
                model=self.model,
                demo_service_url=self.demo_service_url,
                async_ai=True,
            )
        finally:
            with self._lock:
                self._in_flight.discard(website_id)
