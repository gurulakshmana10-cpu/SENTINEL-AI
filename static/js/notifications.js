/* Global UI helpers, Notification Polling & Automatic Spoken Alerts */

(function () {
  "use strict";

  const SPOKEN_STORAGE_KEY = "sentinel_spoken_notification_ids";
  const BASELINE_STORAGE_KEY = "sentinel_notif_baseline_id";

  let voiceSettings = {
    assistant_enabled: 1,
    auto_alerts_enabled: 1,
    speech_rate: 1.0,
    voice_name: "",
    muted: 0,
    notification_sound_enabled: 1,
  };

  function escapeHtml(str) {
    if (str === null || str === undefined) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  function formatTime(isoStr) {
    if (!isoStr) return "—";
    const d = new Date(isoStr);
    if (Number.isNaN(d.getTime())) return isoStr;
    return d.toLocaleString();
  }

  function getSpokenIds() {
    try {
      const raw = localStorage.getItem(SPOKEN_STORAGE_KEY);
      return new Set(raw ? JSON.parse(raw) : []);
    } catch {
      return new Set();
    }
  }

  function markSpokenId(id) {
    try {
      const ids = Array.from(getSpokenIds());
      if (!ids.includes(id)) {
        ids.push(id);
        // Keep last 200 IDs
        const trimmed = ids.slice(-200);
        localStorage.setItem(SPOKEN_STORAGE_KEY, JSON.stringify(trimmed));
      }
    } catch {
      // ignore storage errors
    }
  }

  function playAlertChime() {
    if (!voiceSettings.notification_sound_enabled || voiceSettings.muted) return;
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;
      const ctx = new AudioCtx();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(660, ctx.currentTime);
      osc.frequency.exponentialRampToValueAtTime(880, ctx.currentTime + 0.12);
      gain.gain.setValueAtTime(0.06, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.25);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      osc.stop(ctx.currentTime + 0.26);
    } catch {
      // Browser autoplay policy may block audio before user interaction
    }
  }

  function speakText(text, force = false) {
    if (!text || !("speechSynthesis" in window)) return;
    if (voiceSettings.muted && !force) return;

    try {
      window.speechSynthesis.cancel();
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.rate = Number(voiceSettings.speech_rate || 1.0);
      if (voiceSettings.voice_name) {
        const voices = window.speechSynthesis.getVoices();
        const match = voices.find((v) => v.name === voiceSettings.voice_name);
        if (match) utterance.voice = match;
      }

      const stopBtn = document.getElementById("headerStopSpeakBtn");
      utterance.onstart = () => {
        if (stopBtn) stopBtn.classList.remove("d-none");
      };
      utterance.onend = () => {
        if (stopBtn) stopBtn.classList.add("d-none");
      };
      utterance.onerror = () => {
        if (stopBtn) stopBtn.classList.add("d-none");
      };
      window.speechSynthesis.speak(utterance);
    } catch {
      // ignore synthesis failure
    }
  }

  function stopSpeaking() {
    if ("speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    const stopBtn = document.getElementById("headerStopSpeakBtn");
    if (stopBtn) stopBtn.classList.add("d-none");
  }

  function showToast(title, message, severity = "info") {
    const container = document.getElementById("sentinelToastContainer");
    if (!container) return;
    const borderMap = {
      success: "border-success",
      error: "border-danger",
      warning: "border-warning",
      info: "border-primary",
    };
    const iconMap = {
      success: "bi-check-circle-fill text-success",
      error: "bi-exclamation-octagon-fill text-danger",
      warning: "bi-exclamation-triangle-fill text-warning",
      info: "bi-info-circle-fill text-primary",
    };
    const toastEl = document.createElement("div");
    toastEl.className = `toast show bg-dark text-light border ${borderMap[severity] || "border-primary"} mb-2`;
    toastEl.setAttribute("role", "alert");
    toastEl.innerHTML = `
      <div class="toast-header bg-dark text-light border-bottom border-secondary-subtle">
        <i class="bi ${iconMap[severity] || iconMap.info} me-2"></i>
        <strong class="me-auto">${escapeHtml(title)}</strong>
        <button type="button" class="btn-close btn-close-white" data-bs-dismiss="toast"></button>
      </div>
      <div class="toast-body small">${escapeHtml(message)}</div>
    `;
    container.appendChild(toastEl);
    setTimeout(() => toastEl.remove(), 6000);
  }

  function confirmDialog({ title, body, confirmText = "Confirm", confirmClass = "btn-danger" }) {
    return new Promise((resolve) => {
      const modalEl = document.getElementById("confirmActionModal");
      if (!modalEl) return resolve(window.confirm(body));

      document.getElementById("confirmActionTitle").textContent = title;
      document.getElementById("confirmActionBody").textContent = body;
      const btn = document.getElementById("confirmActionProceedBtn");
      btn.textContent = confirmText;
      btn.className = `btn ${confirmClass}`;

      const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
      let resolved = false;

      const onConfirm = () => {
        resolved = true;
        cleanup();
        modal.hide();
        resolve(true);
      };
      const onHide = () => {
        if (!resolved) {
          cleanup();
          resolve(false);
        }
      };
      const cleanup = () => {
        btn.removeEventListener("click", onConfirm);
        modalEl.removeEventListener("hidden.bs.modal", onHide);
      };

      btn.addEventListener("click", onConfirm);
      modalEl.addEventListener("hidden.bs.modal", onHide);
      modal.show();
    });
  }

  function renderMuteControl() {
    const icon = document.getElementById("headerMuteIcon");
    const label = document.getElementById("headerMuteLabel");
    const btn = document.getElementById("headerMuteBtn");
    if (!icon || !label || !btn) return;
    if (voiceSettings.muted || !voiceSettings.auto_alerts_enabled) {
      icon.className = "bi bi-volume-mute-fill";
      label.textContent = voiceSettings.muted ? "Muted" : "Alerts Off";
      btn.className = "btn btn-sm btn-outline-secondary d-none d-md-inline-flex align-items-center gap-1";
    } else {
      icon.className = "bi bi-volume-up-fill";
      label.textContent = "Voice On";
      btn.className = "btn btn-sm btn-outline-info d-none d-md-inline-flex align-items-center gap-1";
    }
  }

  async function loadVoiceSettings() {
    try {
      const res = await fetch("/api/voice/settings");
      if (!res.ok) return;
      const data = await res.json();
      if (data.voice_settings) {
        voiceSettings = data.voice_settings;
        renderMuteControl();
      }
    } catch {
      // ignore transient error
    }
  }

  async function refreshNotifications() {
    try {
      const res = await fetch("/api/notifications");
      if (!res.ok) return;
      const data = await res.json();
      const notifications = data.notifications || [];
      const unreadCount = data.unread_count || 0;

      const badge = document.getElementById("notifUnreadBadge");
      if (badge) {
        badge.textContent = unreadCount > 99 ? "99+" : String(unreadCount);
        badge.classList.toggle("d-none", unreadCount === 0);
      }

      const listEl = document.getElementById("notifDropdownList");
      if (listEl) {
        if (!notifications.length) {
          listEl.innerHTML = `
            <div class="empty-state py-4">
              <i class="bi bi-bell-slash"></i>
              <div class="small">No notifications yet.</div>
            </div>
          `;
        } else {
          listEl.innerHTML = notifications
            .slice(0, 25)
            .map((n) => {
              const sevColor =
                n.severity === "error"
                  ? "text-danger"
                  : n.severity === "warning"
                  ? "text-warning"
                  : n.severity === "success"
                  ? "text-success"
                  : "text-primary";
              return `
                <div class="notif-item ${n.is_read ? "" : "unread"}" data-notif-id="${n.id}">
                  <div class="d-flex justify-content-between align-items-start gap-2">
                    <div class="fw-semibold small ${sevColor}">${escapeHtml(n.title)}</div>
                    ${n.is_read ? "" : '<span class="badge bg-primary" style="font-size:0.65rem;">New</span>'}
                  </div>
                  <div class="small text-secondary mt-1">${escapeHtml(n.message)}</div>
                  <div class="text-muted mt-1" style="font-size:0.7rem;">${escapeHtml(formatTime(n.created_at))}</div>
                </div>
              `;
            })
            .join("");

          listEl.querySelectorAll(".notif-item").forEach((el) => {
            el.addEventListener("click", async () => {
              const id = el.getAttribute("data-notif-id");
              await fetch(`/api/notifications/${id}/read`, { method: "POST" });
              refreshNotifications();
            });
          });
        }
      }

      // Automatic Spoken Alerts: only announce new state-change notifications once
      let baseline = sessionStorage.getItem(BASELINE_STORAGE_KEY);
      if (baseline === null) {
        const maxId = notifications.length ? Math.max(...notifications.map((n) => n.id)) : 0;
        sessionStorage.setItem(BASELINE_STORAGE_KEY, String(maxId));
        return;
      }

      const baselineNum = Number(baseline);
      const spokenSet = getSpokenIds();
      const newlyArrived = notifications
        .filter((n) => n.id > baselineNum && !spokenSet.has(n.id))
        .sort((a, b) => a.id - b.id);

      if (newlyArrived.length) {
        const latestMax = Math.max(...newlyArrived.map((n) => n.id));
        sessionStorage.setItem(BASELINE_STORAGE_KEY, String(latestMax));

        for (const item of newlyArrived) {
          markSpokenId(item.id);
          if (item.should_speak) {
            playAlertChime();
            if (voiceSettings.auto_alerts_enabled && !voiceSettings.muted) {
              speakText(item.speech_text || item.message);
            }
          }
        }
      }
    } catch {
      // ignore polling error
    }
  }

  async function updateSidebarMonitorStatus() {
    try {
      const res = await fetch("/api/monitoring/status");
      if (!res.ok) return;
      const data = await res.json();
      const dot = document.getElementById("sidebarMonitorDot");
      const text = document.getElementById("sidebarMonitorText");
      if (!dot || !text) return;
      if (data.scheduler_running && data.settings?.monitoring_enabled) {
        dot.className = "pulse-dot green me-2";
        text.textContent = `Monitoring (${data.enabled_websites})`;
      } else {
        dot.className = "pulse-dot orange me-2";
        text.textContent = "Monitor Paused";
      }
    } catch {
      // ignore
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    const mobileBtn = document.getElementById("mobileMenuBtn");
    const sidebar = document.getElementById("sentinelSidebar");
    if (mobileBtn && sidebar) {
      mobileBtn.addEventListener("click", () => sidebar.classList.toggle("open"));
    }

    const markAllBtn = document.getElementById("markAllReadBtn");
    if (markAllBtn) {
      markAllBtn.addEventListener("click", async () => {
        await fetch("/api/notifications/read-all", { method: "POST" });
        refreshNotifications();
      });
    }

    const clearBtn = document.getElementById("clearNotifsBtn");
    if (clearBtn) {
      clearBtn.addEventListener("click", async () => {
        await fetch("/api/notifications", { method: "DELETE" });
        refreshNotifications();
      });
    }

    const stopSpeakBtn = document.getElementById("headerStopSpeakBtn");
    if (stopSpeakBtn) {
      stopSpeakBtn.addEventListener("click", stopSpeaking);
    }

    const muteBtn = document.getElementById("headerMuteBtn");
    if (muteBtn) {
      muteBtn.addEventListener("click", async () => {
        const nextMuted = voiceSettings.muted ? 0 : 1;
        if (nextMuted) stopSpeaking();
        const res = await fetch("/api/voice/settings", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ muted: nextMuted }),
        });
        if (res.ok) {
          const data = await res.json();
          voiceSettings = data.voice_settings;
          renderMuteControl();
          showToast(
            "Voice Alerts",
            nextMuted ? "Voice alerts muted." : "Voice alerts unmuted.",
            "info"
          );
        }
      });
    }

    loadVoiceSettings().then(refreshNotifications);
    updateSidebarMonitorStatus();
    setInterval(refreshNotifications, 3500);
    setInterval(loadVoiceSettings, 10000);
    setInterval(updateSidebarMonitorStatus, 10000);
  });

  window.SentinelUI = {
    escapeHtml,
    formatTime,
    showToast,
    confirmDialog,
    refreshNotifications,
    speakText,
    stopSpeaking,
    getVoiceSettings: () => ({ ...voiceSettings }),
    reloadVoiceSettings: loadVoiceSettings,
  };
})();
