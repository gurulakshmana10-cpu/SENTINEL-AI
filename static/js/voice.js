/* Sentinel Assistant: Browser Speech Recognition, Speech Synthesis & Adaption AI Chat */

(function () {
  "use strict";

  const { escapeHtml, formatTime, showToast, confirmDialog, speakText, stopSpeaking, getVoiceSettings, reloadVoiceSettings } = window.SentinelUI;

  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  let recognition = null;
  let isListening = false;
  let autoSpeakReplies = true;

  function renderChatMessages(messages) {
    const area = document.getElementById("assistantChatArea");
    if (!area) return;

    if (!messages || !messages.length) {
      area.innerHTML = `
        <div class="empty-state my-auto">
          <i class="bi bi-chat-dots"></i>
          <div>Ask Sentinel Assistant about website health, active incidents, or recovery status.</div>
        </div>`;
      return;
    }

    area.innerHTML = messages
      .map((m) => {
        const isUser = m.role === "user";
        const modeIcon = m.input_mode === "voice" ? '<i class="bi bi-mic-fill text-info"></i>' : "";
        const playBtn = !isUser
          ? `<button class="btn btn-link btn-sm p-0 text-info text-decoration-none ms-2 play-msg-btn" data-text="${escapeHtml(m.message)}" title="Read aloud"><i class="bi bi-volume-up-fill"></i></button>`
          : "";
        return `
          <div class="chat-bubble ${isUser ? "user" : "assistant"}">
            <div>${escapeHtml(m.message).replace(/\n/g, "<br>")}</div>
            <div class="chat-meta">
              <span>${isUser ? "Developer" : "Sentinel AI"}</span>
              ${modeIcon}
              <span>${escapeHtml(formatTime(m.created_at))}</span>
              ${playBtn}
            </div>
          </div>`;
      })
      .join("");

    area.querySelectorAll(".play-msg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        speakText(btn.getAttribute("data-text"), true);
      });
    });

    area.scrollTop = area.scrollHeight;
  }

  async function loadChatHistory() {
    const res = await fetch("/api/assistant/history");
    if (!res.ok) return;
    const data = await res.json();
    renderChatMessages(data.messages || []);
  }

  async function sendAssistantMessage(text, inputMode = "text") {
    const cleaned = (text || "").trim();
    if (!cleaned) return;

    const input = document.getElementById("assistantTextInput");
    const sendBtn = document.getElementById("assistantSendBtn");
    if (input) input.value = "";
    if (sendBtn) {
      sendBtn.disabled = true;
      sendBtn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Thinking...';
    }

    try {
      const res = await fetch("/api/assistant/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: cleaned, input_mode: inputMode }),
      });
      const data = await res.json();
      if (!res.ok && data.error) {
        showToast("Assistant Disabled", data.error, "warning");
        return;
      }
      await loadChatHistory();
      if (autoSpeakReplies && data.reply) {
        const vs = getVoiceSettings();
        if (!vs.muted) {
          speakText(data.reply);
        }
      }
    } catch {
      showToast("Chat Error", "Failed to reach Sentinel AI backend.", "error");
    } finally {
      if (sendBtn) {
        sendBtn.disabled = false;
        sendBtn.innerHTML = '<i class="bi bi-send-fill me-1"></i>Send';
      }
    }
  }

  function setListeningUi(active) {
    isListening = active;
    const micBtn = document.getElementById("micToggleBtn");
    const banner = document.getElementById("listeningBanner");
    if (micBtn) {
      micBtn.className = active ? "btn btn-danger listening-ring" : "btn btn-outline-danger";
    }
    if (banner) {
      banner.classList.toggle("d-none", !active);
    }
  }

  function initSpeechRecognition() {
    const micBtn = document.getElementById("micToggleBtn");
    const unsupported = document.getElementById("speechUnsupportedBanner");
    if (!SpeechRecognition) {
      if (unsupported) unsupported.classList.remove("d-none");
      if (micBtn) {
        micBtn.disabled = true;
        micBtn.title = "Speech recognition is not supported in this browser";
      }
      return;
    }

    recognition = new SpeechRecognition();
    recognition.lang = "en-US";
    recognition.interimResults = true;
    recognition.continuous = false;

    recognition.onstart = () => setListeningUi(true);
    recognition.onend = () => setListeningUi(false);

    recognition.onerror = (event) => {
      setListeningUi(false);
      if (event.error === "not-allowed") {
        showToast("Microphone Denied", "Please grant microphone permission in your browser to use voice input.", "warning");
      } else if (event.error !== "aborted") {
        showToast("Voice Input", `Speech recognition error: ${event.error}`, "warning");
      }
    };

    recognition.onresult = (event) => {
      let transcript = "";
      let isFinal = false;
      for (let i = event.resultIndex; i < event.results.length; i++) {
        transcript += event.results[i][0].transcript;
        if (event.results[i].isFinal) isFinal = true;
      }
      const input = document.getElementById("assistantTextInput");
      if (input) input.value = transcript;
      if (isFinal && transcript.trim()) {
        setListeningUi(false);
        sendAssistantMessage(transcript.trim(), "voice");
      }
    };

    micBtn?.addEventListener("click", () => {
      if (isListening) {
        recognition.stop();
      } else {
        stopSpeaking();
        try {
          recognition.start();
        } catch {
          // ignore if already started
        }
      }
    });

    document.getElementById("stopListeningBannerBtn")?.addEventListener("click", () => {
      if (isListening) recognition.stop();
    });
  }

  function syncMuteLabel() {
    const vs = getVoiceSettings();
    const lbl = document.getElementById("assistantMuteLabel");
    if (lbl) lbl.textContent = vs.muted ? "Unmute" : "Mute";
  }

  document.addEventListener("DOMContentLoaded", () => {
    loadChatHistory();
    initSpeechRecognition();
    reloadVoiceSettings().then(syncMuteLabel);

    document.getElementById("assistantChatForm")?.addEventListener("submit", (e) => {
      e.preventDefault();
      const input = document.getElementById("assistantTextInput");
      sendAssistantMessage(input?.value || "", "text");
    });

    document.querySelectorAll(".quick-prompt-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        sendAssistantMessage(btn.textContent, "text");
      });
    });

    document.getElementById("clearChatBtn")?.addEventListener("click", async () => {
      const ok = await confirmDialog({
        title: "Clear Conversation",
        body: "Delete all stored Sentinel Assistant messages?",
        confirmText: "Clear Chat",
      });
      if (!ok) return;
      await fetch("/api/assistant/history", { method: "DELETE" });
      loadChatHistory();
    });

    document.getElementById("assistantSpeakToggleBtn")?.addEventListener("click", () => {
      autoSpeakReplies = !autoSpeakReplies;
      document.getElementById("assistantSpeakLabel").textContent = autoSpeakReplies
        ? "Auto-Speak On"
        : "Auto-Speak Off";
      if (!autoSpeakReplies) stopSpeaking();
    });

    document.getElementById("assistantStopSpeakBtn")?.addEventListener("click", stopSpeaking);

    document.getElementById("assistantMuteBtn")?.addEventListener("click", async () => {
      const vs = getVoiceSettings();
      const nextMuted = vs.muted ? 0 : 1;
      if (nextMuted) stopSpeaking();
      await fetch("/api/voice/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ muted: nextMuted }),
      });
      await reloadVoiceSettings();
      syncMuteLabel();
    });
  });
})();
