/* Overview Dashboard KPIs, Chart.js visualizations & Demo Controls */

(function () {
  "use strict";

  const { escapeHtml, formatTime, showToast, refreshNotifications } = window.SentinelUI;

  let healthChart = null;
  let uptimeChart = null;
  let incidentChart = null;
  let recoveryChart = null;

  Chart.defaults.color = "#94a3b8";
  Chart.defaults.borderColor = "rgba(30, 49, 86, 0.7)";

  function badgeForRecovery(status) {
    const map = {
      recovered: '<span class="status-badge badge-green">Recovered</span>',
      waiting_approval: '<span class="status-badge badge-orange">Waiting Approval</span>',
      approved: '<span class="status-badge badge-blue">Approved</span>',
      in_progress: '<span class="status-badge badge-blue">In Progress</span>',
      rejected: '<span class="status-badge badge-grey">Rejected</span>',
      failed: '<span class="status-badge badge-red">Failed</span>',
      manual_required: '<span class="status-badge badge-orange">Manual Required</span>',
    };
    return map[status] || `<span class="status-badge badge-grey">${escapeHtml(status)}</span>`;
  }

  function badgeForAi(status) {
    const map = {
      completed: '<span class="status-badge badge-green">Completed</span>',
      pending: '<span class="status-badge badge-blue">Analyzing</span>',
      failed: '<span class="status-badge badge-red">Error</span>',
      not_configured: '<span class="status-badge badge-orange">No API Key</span>',
    };
    return map[status] || `<span class="status-badge badge-grey">${escapeHtml(status)}</span>`;
  }

  function renderCharts(charts) {
    const hd = charts.health_distribution || {};
    const healthData = [hd.healthy || 0, hd.down || 0, hd.unknown || 0, hd.inactive || 0];

    const hCtx = document.getElementById("healthDistributionChart");
    if (hCtx) {
      if (healthChart) {
        healthChart.data.datasets[0].data = healthData;
        healthChart.update();
      } else {
        healthChart = new Chart(hCtx, {
          type: "doughnut",
          data: {
            labels: ["Healthy", "Down / Error", "Monitoring", "Inactive"],
            datasets: [
              {
                data: healthData,
                backgroundColor: ["#10b981", "#ef4444", "#3b82f6", "#64748b"],
                borderWidth: 0,
              },
            ],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { position: "bottom" } },
          },
        });
      }
    }

    const trends = charts.uptime_trends || [];
    const tLabels = trends.map((t) => `${t.label} (${t.website_name})`);
    const tUptime = trends.map((t) => t.uptime_value);
    const tResp = trends.map((t) => t.response_time_ms);

    const uCtx = document.getElementById("uptimeTrendsChart");
    if (uCtx) {
      if (uptimeChart) {
        uptimeChart.data.labels = tLabels;
        uptimeChart.data.datasets[0].data = tUptime;
        uptimeChart.data.datasets[1].data = tResp;
        uptimeChart.update();
      } else {
        uptimeChart = new Chart(uCtx, {
          type: "line",
          data: {
            labels: tLabels,
            datasets: [
              {
                label: "Availability (%)",
                data: tUptime,
                borderColor: "#10b981",
                backgroundColor: "rgba(16, 185, 129, 0.15)",
                fill: true,
                tension: 0.25,
                yAxisID: "y",
              },
              {
                label: "Response Time (ms)",
                data: tResp,
                borderColor: "#3b82f6",
                backgroundColor: "rgba(59, 130, 246, 0.15)",
                tension: 0.25,
                yAxisID: "y1",
              },
            ],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: {
              x: { ticks: { maxTicksLimit: 8 } },
              y: { min: 0, max: 105, position: "left", title: { display: true, text: "Uptime %" } },
              y1: { min: 0, position: "right", grid: { drawOnChartArea: false }, title: { display: true, text: "ms" } },
            },
          },
        });
      }
    }

    const incStats = charts.incident_stats || [];
    const incLabels = incStats.length ? incStats.map((i) => i.error_type) : ["No Incidents"];
    const incValues = incStats.length ? incStats.map((i) => i.count) : [0];

    const iCtx = document.getElementById("incidentStatsChart");
    if (iCtx) {
      if (incidentChart) {
        incidentChart.data.labels = incLabels;
        incidentChart.data.datasets[0].data = incValues;
        incidentChart.update();
      } else {
        incidentChart = new Chart(iCtx, {
          type: "bar",
          data: {
            labels: incLabels,
            datasets: [
              {
                label: "Incidents",
                data: incValues,
                backgroundColor: "#ef4444",
                borderRadius: 6,
              },
            ],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { display: false } },
            scales: { y: { beginAtZero: true, ticks: { precision: 0 } } },
          },
        });
      }
    }

    const recMap = charts.recovery_stats || {};
    const recLabels = ["Recovered", "Waiting Approval", "Approved", "Rejected", "Failed", "Manual Required"];
    const recValues = [
      recMap.recovered || 0,
      recMap.waiting_approval || 0,
      recMap.approved || 0,
      recMap.rejected || 0,
      recMap.failed || 0,
      recMap.manual_required || 0,
    ];

    const rCtx = document.getElementById("recoveryStatsChart");
    if (rCtx) {
      if (recoveryChart) {
        recoveryChart.data.datasets[0].data = recValues;
        recoveryChart.update();
      } else {
        recoveryChart = new Chart(rCtx, {
          type: "bar",
          data: {
            labels: recLabels,
            datasets: [
              {
                label: "Count",
                data: recValues,
                backgroundColor: ["#10b981", "#f59e0b", "#3b82f6", "#64748b", "#ef4444", "#fb923c"],
                borderRadius: 6,
              },
            ],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { display: false } },
            scales: { y: { beginAtZero: true, ticks: { precision: 0 } } },
          },
        });
      }
    }
  }

  async function loadDashboard() {
    try {
      const res = await fetch("/api/dashboard/stats");
      if (!res.ok) return;
      const data = await res.json();
      const k = data.kpis || {};

      document.getElementById("kpiTotalWebsites").textContent = k.total_websites ?? 0;
      document.getElementById("kpiHealthyWebsites").textContent = k.healthy_websites ?? 0;
      document.getElementById("kpiErrorWebsites").textContent = k.error_websites ?? 0;
      document.getElementById("kpiPendingApprovals").textContent = k.pending_approvals ?? 0;
      document.getElementById("kpiTotalIncidents").textContent = k.total_incidents ?? 0;
      document.getElementById("kpiSuccessfulRecoveries").textContent = k.successful_recoveries ?? 0;

      renderCharts(data.charts || {});

      // Render Pending Approvals
      const pendingEl = document.getElementById("dashPendingApprovals");
      const pending = data.pending_approvals || [];
      if (!pending.length) {
        pendingEl.innerHTML = `
          <div class="empty-state py-4">
            <i class="bi bi-check2-all"></i>
            <div class="small">No pending recovery approvals.</div>
          </div>`;
      } else {
        pendingEl.innerHTML = pending
          .map(
            (p) => `
          <div class="p-3 rounded-3 mb-2 border border-warning-subtle bg-dark bg-opacity-50">
            <div class="d-flex justify-content-between align-items-center">
              <strong class="small text-warning">Incident #${p.incident_id} — ${escapeHtml(p.website_name)}</strong>
              <span class="status-badge badge-orange">Approval Pending</span>
            </div>
            <div class="small text-secondary mt-1">${escapeHtml(p.error_type)} • ${escapeHtml(formatTime(p.detected_at))}</div>
            <div class="small text-light mt-1">Action: <code>${escapeHtml(p.action_name)}</code></div>
          </div>`
          )
          .join("");
      }

      // Render Recent Incidents
      const tbody = document.getElementById("dashRecentIncidentsBody");
      const incidents = data.recent_incidents || [];
      if (!incidents.length) {
        tbody.innerHTML = `<tr><td colspan="5" class="text-center text-secondary py-4">No incidents recorded yet.</td></tr>`;
      } else {
        tbody.innerHTML = incidents
          .map(
            (inc) => `
          <tr>
            <td>#${inc.id}</td>
            <td>
              <div class="fw-semibold">${escapeHtml(inc.website_name)}</div>
              <div class="small text-muted">${escapeHtml(formatTime(inc.detected_at))}</div>
            </td>
            <td><span class="status-badge badge-red">${escapeHtml(inc.error_type)}</span></td>
            <td>${badgeForAi(inc.ai_analysis_status)}</td>
            <td>${badgeForRecovery(inc.recovery_status)}</td>
          </tr>`
          )
          .join("");
      }
    } catch {
      // ignore transient error
    }
  }

  async function refreshDemoStatus() {
    const statusEl = document.getElementById("demoStatusText");
    if (!statusEl) return;
    try {
      const res = await fetch("/api/demo/status");
      const data = await res.json();
      if (!data.reachable) {
        statusEl.innerHTML = `<span class="text-warning"><i class="bi bi-exclamation-circle me-1"></i>Demo app offline at <code>${escapeHtml(data.demo_url)}</code>. Start <code>python demo_app/server.py</code> to test live failure &amp; recovery.</span>`;
      } else if (data.healthy) {
        statusEl.innerHTML = `<span class="text-success"><i class="bi bi-check-circle-fill me-1"></i>Demo app online &amp; HEALTHY at <code>${escapeHtml(data.demo_url)}</code> (Restarts: ${data.restart_count})</span>`;
      } else {
        statusEl.innerHTML = `<span class="text-danger"><i class="bi bi-x-octagon-fill me-1"></i>Demo app at <code>${escapeHtml(data.demo_url)}</code> is FAILING (HTTP ${data.failure_status_code}: ${escapeHtml(data.failure_reason)})</span>`;
      }
    } catch {
      statusEl.textContent = "Unable to query demo service status.";
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    loadDashboard();
    refreshDemoStatus();
    setInterval(loadDashboard, 5000);
    setInterval(refreshDemoStatus, 5000);

    document.getElementById("demoRegisterBtn")?.addEventListener("click", async () => {
      const res = await fetch("/api/demo/register", { method: "POST" });
      const data = await res.json();
      showToast("Demo Service", data.message || data.error || "Done", res.ok ? "success" : "error");
      loadDashboard();
      refreshNotifications();
    });

    async function triggerFailure(code) {
      const res = await fetch("/api/demo/fail", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status_code: code, reason: `Controlled HTTP ${code} test outage triggered from Dashboard.` }),
      });
      const data = await res.json();
      if (res.ok) {
        showToast("Demo Failure Injected", `Demo app is now returning HTTP ${code}.`, "warning");
      } else {
        showToast("Demo Error", data.error || "Failed to trigger outage.", "error");
      }
      refreshDemoStatus();
      setTimeout(() => {
        loadDashboard();
        refreshNotifications();
      }, 600);
    }

    document.getElementById("demoTrigger503Btn")?.addEventListener("click", () => triggerFailure(503));
    document.getElementById("demoTrigger500Btn")?.addEventListener("click", () => triggerFailure(500));
  });
})();
