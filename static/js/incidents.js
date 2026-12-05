/* Incident Management, AI Analysis, Recovery Approval & Incident History */

(function () {
  "use strict";

  const { escapeHtml, formatTime, showToast, confirmDialog, refreshNotifications } = window.SentinelUI;

  function aiBadge(status) {
    const map = {
      completed: '<span class="status-badge badge-green">Completed</span>',
      pending: '<span class="status-badge badge-blue">Analyzing</span>',
      failed: '<span class="status-badge badge-red">Failed</span>',
      not_configured: '<span class="status-badge badge-orange">Key Missing</span>',
    };
    return map[status] || `<span class="status-badge badge-grey">${escapeHtml(status || "—")}</span>`;
  }

  function approvalBadge(decision) {
    const map = {
      pending: '<span class="status-badge badge-orange">Pending Approval</span>',
      approved: '<span class="status-badge badge-blue">Approved</span>',
      rejected: '<span class="status-badge badge-grey">Rejected</span>',
    };
    return map[decision] || `<span class="status-badge badge-grey">${escapeHtml(decision || "—")}</span>`;
  }

  function recoveryBadge(status) {
    const map = {
      recovered: '<span class="status-badge badge-green">Recovery Successful</span>',
      waiting_approval: '<span class="status-badge badge-orange">Waiting for Approval</span>',
      approved: '<span class="status-badge badge-blue">Approved</span>',
      in_progress: '<span class="status-badge badge-blue">Recovery In Progress</span>',
      rejected: '<span class="status-badge badge-grey">Rejected</span>',
      failed: '<span class="status-badge badge-red">Recovery Failed</span>',
      manual_required: '<span class="status-badge badge-orange">Manual Required</span>',
      succeeded: '<span class="status-badge badge-green">Recovery Successful</span>',
      pending_approval: '<span class="status-badge badge-orange">Waiting for Approval</span>',
      blocked: '<span class="status-badge badge-orange">Manual Required</span>',
    };
    return map[status] || `<span class="status-badge badge-grey">${escapeHtml(status || "—")}</span>`;
  }

  async function openIncidentModal(incidentId) {
    const modalEl = document.getElementById("incidentDetailModal");
    if (!modalEl) return;
    const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
    document.getElementById("incidentDetailTitle").textContent = `Incident #${incidentId}`;
    document.getElementById("incidentDetailBody").innerHTML = "Loading incident details...";
    modal.show();

    const res = await fetch(`/api/incidents/${incidentId}`);
    if (!res.ok) {
      document.getElementById("incidentDetailBody").innerHTML = '<div class="text-danger">Could not load incident details.</div>';
      return;
    }
    const { incident, ai_analysis, recovery_action, approval } = await res.json();

    const aiSection = ai_analysis && ai_analysis.status === "completed"
      ? `
        <div class="p-3 rounded-3 border border-info-subtle bg-dark bg-opacity-50 mb-3">
          <div class="d-flex justify-content-between align-items-center mb-2">
            <strong class="text-info"><i class="bi bi-cpu-fill me-1"></i>Adaption AI Analysis (${escapeHtml(ai_analysis.model_name)})</strong>
            <span class="badge bg-info text-dark text-uppercase">${escapeHtml(ai_analysis.severity || "high")}</span>
          </div>
          <div class="small mb-2"><strong>Root Cause:</strong> ${escapeHtml(ai_analysis.root_cause)}</div>
          <div class="small mb-2"><strong>Simple Explanation:</strong> ${escapeHtml(ai_analysis.simple_explanation)}</div>
          <div class="small mb-2"><strong>Recommended Recovery:</strong> ${escapeHtml(ai_analysis.recommended_action)}</div>
          <div class="small mb-2"><strong>Reason:</strong> ${escapeHtml(ai_analysis.recommendation_reason)}</div>
          <div class="small"><strong>Verification Steps:</strong><br><pre class="mb-0 mt-1 text-secondary" style="white-space:pre-wrap;">${escapeHtml(ai_analysis.verification_steps)}</pre></div>
        </div>`
      : `
        <div class="alert alert-warning small mb-3">
          <strong>AI Analysis Status (${escapeHtml(incident.ai_analysis_status)}):</strong>
          ${escapeHtml(ai_analysis?.error_message || "Analysis not yet completed.")}
          <div class="mt-2">
            <button class="btn btn-sm btn-outline-info" onclick="window.IncidentActions.runAi(${incident.id})">
              <i class="bi bi-cpu me-1"></i>Run Adaption AI Analysis
            </button>
          </div>
        </div>`;

    const approvalBtns =
      approval && approval.decision === "pending"
        ? `
          <div class="d-flex gap-2 mt-3">
            <button class="btn btn-success btn-sm" onclick="window.IncidentActions.approve(${incident.id}, true)">
              <i class="bi bi-check-circle-fill me-1"></i>APPROVE RECOVERY
            </button>
            <button class="btn btn-danger btn-sm" onclick="window.IncidentActions.reject(${incident.id})">
              <i class="bi bi-x-circle-fill me-1"></i>REJECT RECOVERY
            </button>
          </div>`
        : "";

    document.getElementById("incidentDetailBody").innerHTML = `
      <div class="row g-2 small mb-3">
        <div class="col-md-6"><strong>Website:</strong> ${escapeHtml(incident.website_name)} (<a href="${escapeHtml(incident.website_url)}" target="_blank">${escapeHtml(incident.website_url)}</a>)</div>
        <div class="col-md-6"><strong>Detected At:</strong> ${escapeHtml(formatTime(incident.detected_at))}</div>
        <div class="col-md-4"><strong>Error Type:</strong> <span class="text-danger">${escapeHtml(incident.error_type)}</span></div>
        <div class="col-md-4"><strong>HTTP Status:</strong> ${incident.http_status_code ?? "N/A"}</div>
        <div class="col-md-4"><strong>Response Time:</strong> ${incident.response_time_ms !== null ? `${incident.response_time_ms} ms` : "N/A"}</div>
        <div class="col-12"><strong>Error Description:</strong> ${escapeHtml(incident.error_description)}</div>
      </div>
      ${aiSection}
      <div class="p-3 rounded-3 border border-secondary-subtle bg-dark bg-opacity-50 small">
        <div class="d-flex justify-content-between align-items-center mb-2">
          <strong><i class="bi bi-wrench-adjustable me-1 text-warning"></i>Recovery &amp; Approval</strong>
          ${recoveryBadge(incident.recovery_status)}
        </div>
        <div><strong>Proposed Action:</strong> <code>${escapeHtml(recovery_action?.action_name || "N/A")}</code></div>
        <div><strong>Expected Result:</strong> ${escapeHtml(recovery_action?.expected_result || "—")}</div>
        <div><strong>Approval Decision:</strong> ${approvalBadge(approval?.decision)} ${approval?.decided_at ? `at ${escapeHtml(formatTime(approval.decided_at))}` : ""}</div>
        ${recovery_action?.verification_result ? `<div><strong>Verification Result:</strong> ${escapeHtml(recovery_action.verification_result)} (HTTP ${recovery_action.verification_http_status ?? "N/A"})</div>` : ""}
        ${approvalBtns}
      </div>
      <div class="mt-3">
        <strong class="small text-secondary">Diagnostic Payload</strong>
        <pre class="p-2 rounded bg-black bg-opacity-50 small text-info mt-1 mb-0" style="max-height:150px;overflow:auto;">${escapeHtml(incident.diagnostics_json || "{}")}</pre>
      </div>`;
  }

  // 1. Incidents Page
  async function loadIncidentsTable() {
    const tbody = document.getElementById("incidentsTableBody");
    if (!tbody) return;

    const search = document.getElementById("incSearchInput")?.value.trim() || "";
    const status = document.getElementById("incStatusFilter")?.value || "";
    const params = new URLSearchParams();
    if (search) params.set("search", search);
    if (status) params.set("recovery_status", status);

    const res = await fetch(`/api/incidents?${params.toString()}`);
    const data = await res.json();
    const list = data.incidents || [];

    if (!list.length) {
      tbody.innerHTML = `<tr><td colspan="9"><div class="empty-state"><i class="bi bi-shield-check"></i><div>No incidents match your filter.</div></div></td></tr>`;
      return;
    }

    tbody.innerHTML = list
      .map(
        (inc) => `
      <tr>
        <td>#${inc.id}</td>
        <td><div class="fw-semibold">${escapeHtml(inc.website_name)}</div><div class="small text-muted">${escapeHtml(inc.website_url)}</div></td>
        <td><span class="status-badge badge-red">${escapeHtml(inc.error_type)}</span></td>
        <td class="small text-secondary">${escapeHtml(formatTime(inc.detected_at))}</td>
        <td>${aiBadge(inc.ai_analysis_status)}</td>
        <td class="small">${escapeHtml((inc.recommended_action || inc.action_name || "Pending").slice(0, 55))}</td>
        <td>${approvalBadge(inc.approval_decision)}</td>
        <td>${recoveryBadge(inc.recovery_status)}</td>
        <td><button class="btn btn-sm btn-outline-info" onclick="window.IncidentActions.openModal(${inc.id})"><i class="bi bi-eye me-1"></i>Open</button></td>
      </tr>`
      )
      .join("");
  }

  // 2. AI Analysis Page
  async function loadAiAnalysisPage() {
    const container = document.getElementById("aiAnalysesContainer");
    if (!container) return;

    const statusRes = await fetch("/api/ai/status");
    const statusData = await statusRes.json();
    const statusEl = document.getElementById("aiEngineStatusText");
    if (statusEl) {
      statusEl.innerHTML = statusData.configured
        ? `<span class="text-success"><i class="bi bi-check-circle-fill me-1"></i>Configured • Provider: Adaption Labs • Model: <code>${escapeHtml(statusData.model)}</code></span>`
        : `<span class="text-warning"><i class="bi bi-exclamation-triangle-fill me-1"></i>ADAPTION_API_KEY is not configured in <code>.env</code>. Add your key to enable real AI diagnosis.</span>`;
    }

    const res = await fetch("/api/incidents");
    const data = await res.json();
    const list = data.incidents || [];

    if (!list.length) {
      container.innerHTML = `<div class="col-12"><div class="sentinel-card empty-state"><i class="bi bi-cpu"></i><div>No incidents have occurred yet for AI analysis.</div></div></div>`;
      return;
    }

    container.innerHTML = list
      .map(
        (inc) => `
      <div class="col-lg-6">
        <div class="sentinel-card h-100">
          <div class="d-flex justify-content-between align-items-start gap-2 mb-2">
            <div>
              <h6 class="mb-0 fw-semibold">Incident #${inc.id} — ${escapeHtml(inc.website_name)}</h6>
              <div class="small text-muted">${escapeHtml(inc.error_type)} • ${escapeHtml(formatTime(inc.detected_at))}</div>
            </div>
            ${aiBadge(inc.ai_analysis_status)}
          </div>
          ${
            inc.ai_analysis_status === "completed"
              ? `
            <div class="small mt-2"><strong>Root Cause:</strong> ${escapeHtml(inc.root_cause)}</div>
            <div class="small mt-2 text-secondary"><strong>Explanation:</strong> ${escapeHtml(inc.simple_explanation)}</div>
            <div class="small mt-2"><strong>Recommended Action:</strong> <span class="text-info">${escapeHtml(inc.recommended_action)}</span></div>
            <div class="small mt-2 text-secondary"><strong>Reason:</strong> ${escapeHtml(inc.recommendation_reason)}</div>
            <div class="small mt-2"><strong>Severity:</strong> <span class="badge bg-secondary text-uppercase">${escapeHtml(inc.severity || "high")}</span></div>
            <div class="small mt-2"><strong>Verification Steps:</strong><pre class="mb-0 mt-1 text-secondary" style="white-space:pre-wrap;">${escapeHtml(inc.verification_steps)}</pre></div>`
              : `
            <div class="alert alert-warning small mt-3 mb-2">
              ${escapeHtml(inc.ai_error_message || "AI analysis has not completed for this incident.")}
            </div>`
          }
          <div class="mt-3 d-flex gap-2">
            <button class="btn btn-sm btn-outline-info" onclick="window.IncidentActions.runAi(${inc.id})">
              <i class="bi bi-arrow-repeat me-1"></i>${inc.ai_analysis_status === "completed" ? "Re-run Analysis" : "Run Adaption AI"}
            </button>
            <a href="/recovery" class="btn btn-sm btn-outline-primary">Go to Recovery Queue</a>
          </div>
        </div>
      </div>`
      )
      .join("");
  }

  // 3. Recovery Management Page
  async function loadRecoveryQueue() {
    const container = document.getElementById("recoveryQueueContainer");
    if (!container) return;

    const res = await fetch("/api/recovery/queue");
    const data = await res.json();
    const list = data.recoveries || [];

    if (!list.length) {
      container.innerHTML = `<div class="col-12"><div class="sentinel-card empty-state"><i class="bi bi-shield-check"></i><div>No recovery requests in queue.</div></div></div>`;
      return;
    }

    container.innerHTML = list
      .map((item) => {
        const isPending = item.approval_decision === "pending";
        const isApprovedNotRun = item.approval_decision === "approved" && (item.status === "approved" || item.status === "failed");
        return `
        <div class="col-12">
          <div class="sentinel-card ${isPending ? "border-warning-subtle" : ""}">
            <div class="d-flex flex-wrap justify-content-between align-items-start gap-2 mb-3">
              <div>
                <h6 class="mb-1 fw-semibold">Incident #${item.incident_id} — ${escapeHtml(item.website_name)}</h6>
                <div class="small text-secondary">${escapeHtml(item.website_url)} • Error: <span class="text-danger">${escapeHtml(item.error_type)}</span> (HTTP ${item.incident_http_status ?? "N/A"}) • Detected: ${escapeHtml(formatTime(item.detected_at))}</div>
              </div>
              <div class="d-flex gap-2 align-items-center">
                ${approvalBadge(item.approval_decision)}
                ${recoveryBadge(item.status)}
              </div>
            </div>

            <div class="row g-3 small mb-3">
              <div class="col-md-6">
                <div class="p-3 rounded bg-dark bg-opacity-50 h-100 border border-secondary-subtle">
                  <div class="text-info fw-semibold mb-1"><i class="bi bi-cpu me-1"></i>AI Root Cause &amp; Explanation</div>
                  <div><strong>Root Cause:</strong> ${escapeHtml(item.ai_root_cause || "Awaiting or unavailable AI analysis.")}</div>
                  <div class="mt-1 text-secondary">${escapeHtml(item.ai_simple_explanation || item.error_description)}</div>
                </div>
              </div>
              <div class="col-md-6">
                <div class="p-3 rounded bg-dark bg-opacity-50 h-100 border border-secondary-subtle">
                  <div class="text-warning fw-semibold mb-1"><i class="bi bi-wrench-adjustable me-1"></i>Proposed Recovery Action</div>
                  <div><strong>Action:</strong> <code>${escapeHtml(item.action_name)}</code></div>
                  <div class="mt-1"><strong>Explanation:</strong> ${escapeHtml(item.ai_recommendation_reason || item.explanation || "—")}</div>
                  <div class="mt-1"><strong>Expected Result:</strong> ${escapeHtml(item.expected_result || "—")}</div>
                </div>
              </div>
            </div>

            ${
              item.verification_result
                ? `
              <div class="p-2 px-3 rounded bg-black bg-opacity-40 small mb-3 border border-secondary-subtle">
                <strong>Verification Result:</strong> ${escapeHtml(item.verification_result)}
                ${item.verification_http_status ? ` • HTTP ${item.verification_http_status}` : ""}
                ${item.verification_response_time_ms !== null ? ` • ${item.verification_response_time_ms} ms` : ""}
                ${item.verification_checked_at ? ` • Checked ${escapeHtml(formatTime(item.verification_checked_at))}` : ""}
                ${item.error_message ? `<div class="text-danger mt-1">${escapeHtml(item.error_message)}</div>` : ""}
              </div>`
                : ""
            }

            <div class="d-flex flex-wrap gap-2">
              ${
                isPending
                  ? `
                <button class="btn btn-success btn-sm" onclick="window.IncidentActions.approve(${item.incident_id}, true)">
                  <i class="bi bi-check-circle-fill me-1"></i>APPROVE RECOVERY
                </button>
                <button class="btn btn-danger btn-sm" onclick="window.IncidentActions.reject(${item.incident_id})">
                  <i class="bi bi-x-circle-fill me-1"></i>REJECT RECOVERY
                </button>`
                  : ""
              }
              ${
                isApprovedNotRun
                  ? `
                <button class="btn btn-primary btn-sm" onclick="window.IncidentActions.executeOnly(${item.incident_id})">
                  <i class="bi bi-play-circle-fill me-1"></i>Execute Approved Recovery
                </button>`
                  : ""
              }
              <button class="btn btn-outline-info btn-sm" onclick="window.IncidentActions.verify(${item.incident_id})">
                <i class="bi bi-shield-check me-1"></i>Re-verify Website Health
              </button>
            </div>
          </div>
        </div>`;
      })
      .join("");
  }

  // 4. Incident History Page
  async function loadHistoryTable() {
    const tbody = document.getElementById("historyTableBody");
    if (!tbody) return;

    const params = new URLSearchParams();
    const s = document.getElementById("histSearch")?.value.trim();
    const st = document.getElementById("histStatus")?.value;
    const df = document.getElementById("histDateFrom")?.value;
    const dt = document.getElementById("histDateTo")?.value;
    const sb = document.getElementById("histSortBy")?.value;
    if (s) params.set("search", s);
    if (st) params.set("recovery_status", st);
    if (df) params.set("date_from", df);
    if (dt) params.set("date_to", dt);
    if (sb) params.set("sort_by", sb);

    const res = await fetch(`/api/history?${params.toString()}`);
    const data = await res.json();
    const rows = data.incidents || [];

    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="10"><div class="empty-state"><i class="bi bi-clock-history"></i><div>No historical incidents found.</div></div></td></tr>`;
      return;
    }

    tbody.innerHTML = rows
      .map(
        (r) => `
      <tr>
        <td>#${r.id}</td>
        <td class="fw-semibold">${escapeHtml(r.website_name)}</td>
        <td><span class="status-badge badge-red">${escapeHtml(r.error_type)}</span></td>
        <td class="small text-secondary">${escapeHtml(formatTime(r.detected_at))}</td>
        <td class="small">${escapeHtml((r.root_cause || r.ai_error_message || r.ai_analysis_status || "—").slice(0, 60))}</td>
        <td class="small">${escapeHtml((r.recommended_action || r.action_name || "—").slice(0, 50))}</td>
        <td>${approvalBadge(r.approval_decision)}</td>
        <td>${recoveryBadge(r.verification_result ? (r.recovery_status === "recovered" ? "recovered" : r.recovery_status) : r.recovery_status)}</td>
        <td class="small text-secondary">${escapeHtml(formatTime(r.verification_checked_at || r.resolved_at))}</td>
        <td><button class="btn btn-sm btn-outline-info" onclick="window.IncidentActions.openModal(${r.id})">View</button></td>
      </tr>`
      )
      .join("");
  }

  function refreshCurrentView() {
    loadIncidentsTable();
    loadAiAnalysisPage();
    loadRecoveryQueue();
    loadHistoryTable();
  }

  window.IncidentActions = {
    openModal: openIncidentModal,

    async runAi(incidentId) {
      showToast("Adaption AI", `Requesting AI diagnosis for Incident #${incidentId}...`, "info");
      const res = await fetch(`/api/incidents/${incidentId}/analyze`, { method: "POST" });
      const data = await res.json();
      const ai = data.ai_analysis || {};
      if (ai.status === "completed") {
        showToast("AI Analysis Complete", `Diagnosis saved for Incident #${incidentId}.`, "success");
      } else {
        showToast("AI Analysis Notice", ai.error_message || "Adaption AI could not analyze incident.", "warning");
      }
      refreshCurrentView();
      refreshNotifications();
      if (document.getElementById("incidentDetailModal")?.classList.contains("show")) {
        openIncidentModal(incidentId);
      }
    },

    async approve(incidentId, executeImmediately = true) {
      const confirmed = await confirmDialog({
        title: "Approve Recovery Action",
        body: `Confirm explicit developer approval to execute authorized recovery for Incident #${incidentId}?`,
        confirmText: "APPROVE RECOVERY",
        confirmClass: "btn-success",
      });
      if (!confirmed) return;

      showToast("Recovery", `Executing approved recovery for Incident #${incidentId}...`, "info");
      const res = await fetch(`/api/recovery/${incidentId}/approve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ decided_by: "Developer", source: "ui", execute_immediately: executeImmediately }),
      });
      const data = await res.json();
      if (res.ok && data.execution_ok !== false) {
        showToast("Recovery Successful", `Incident #${incidentId} recovered and verified.`, "success");
      } else {
        showToast("Recovery Notice", data.error || data.execution?.error_message || "Recovery requires attention.", "warning");
      }
      refreshCurrentView();
      refreshNotifications();
      if (document.getElementById("incidentDetailModal")?.classList.contains("show")) {
        openIncidentModal(incidentId);
      }
    },

    async reject(incidentId) {
      const confirmed = await confirmDialog({
        title: "Reject Recovery Action",
        body: `Reject automated recovery for Incident #${incidentId}? No recovery action will execute.`,
        confirmText: "REJECT RECOVERY",
        confirmClass: "btn-danger",
      });
      if (!confirmed) return;

      const res = await fetch(`/api/recovery/${incidentId}/reject`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ decided_by: "Developer" }),
      });
      const data = await res.json();
      showToast("Recovery Rejected", data.message || data.error || "Updated.", res.ok ? "info" : "error");
      refreshCurrentView();
      refreshNotifications();
      if (document.getElementById("incidentDetailModal")?.classList.contains("show")) {
        openIncidentModal(incidentId);
      }
    },

    async executeOnly(incidentId) {
      const res = await fetch(`/api/recovery/${incidentId}/execute`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ source: "ui" }),
      });
      const data = await res.json();
      showToast("Recovery Execution", data.verification_result || data.error || "Completed.", res.ok ? "success" : "error");
      refreshCurrentView();
      refreshNotifications();
    },

    async verify(incidentId) {
      const res = await fetch(`/api/recovery/${incidentId}/verify`, { method: "POST" });
      const data = await res.json();
      showToast("Verification Check", `${data.verification_result || "Done"} (HTTP ${data.verification_http_status ?? "N/A"})`, res.ok ? "success" : "warning");
      refreshCurrentView();
      refreshNotifications();
    },
  };

  document.addEventListener("DOMContentLoaded", () => {
    refreshCurrentView();

    document.getElementById("refreshIncidentsBtn")?.addEventListener("click", loadIncidentsTable);
    document.getElementById("incSearchInput")?.addEventListener("input", loadIncidentsTable);
    document.getElementById("incStatusFilter")?.addEventListener("change", loadIncidentsTable);

    document.getElementById("refreshRecoveryBtn")?.addEventListener("click", loadRecoveryQueue);
    document.getElementById("histApplyBtn")?.addEventListener("click", loadHistoryTable);

    document.getElementById("testAdaptionConnBtn")?.addEventListener("click", async () => {
      const btn = document.getElementById("testAdaptionConnBtn");
      btn.disabled = true;
      btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Testing...';
      try {
        const res = await fetch("/api/ai/test", { method: "POST" });
        const data = await res.json();
        showToast("Adaption Connectivity", data.message, data.connected ? "success" : "warning");
      } finally {
        btn.disabled = false;
        btn.innerHTML = '<i class="bi bi-plug-fill me-1"></i>Test Adaption Connectivity';
      }
    });
  });
})();
