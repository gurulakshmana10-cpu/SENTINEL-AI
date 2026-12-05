/* Website Monitoring CRUD, manual checks & check history modal */

(function () {
  "use strict";

  const { escapeHtml, formatTime, showToast, confirmDialog, refreshNotifications } = window.SentinelUI;

  function statusBadge(site) {
    if (!site.is_enabled || site.status === "inactive") {
      return '<span class="status-badge badge-grey"><span class="pulse-dot grey"></span>Inactive</span>';
    }
    if (site.status === "healthy") {
      return '<span class="status-badge badge-green"><span class="pulse-dot green"></span>Healthy</span>';
    }
    if (site.status === "down") {
      return '<span class="status-badge badge-red"><span class="pulse-dot red"></span>Down</span>';
    }
    return '<span class="status-badge badge-blue"><span class="pulse-dot blue"></span>Monitoring</span>';
  }

  async function loadWebsites() {
    const tbody = document.getElementById("websitesTableBody");
    if (!tbody) return;

    try {
      const res = await fetch("/api/websites");
      const data = await res.json();
      const sites = data.websites || [];

      if (!sites.length) {
        tbody.innerHTML = `
          <tr>
            <td colspan="7">
              <div class="empty-state">
                <i class="bi bi-globe"></i>
                <div>No websites registered yet. Add a website on the left to start monitoring.</div>
              </div>
            </td>
          </tr>`;
        return;
      }

      tbody.innerHTML = sites
        .map(
          (s) => `
        <tr>
          <td>
            <div class="fw-semibold">${escapeHtml(s.name)}</div>
            <div class="small text-muted">Every ${s.check_interval}s</div>
          </td>
          <td><a href="${escapeHtml(s.url)}" target="_blank" rel="noopener" class="text-info text-decoration-none small">${escapeHtml(s.url)}</a></td>
          <td>${statusBadge(s)}</td>
          <td>${s.last_http_status ? `<span class="badge ${s.last_http_status < 400 ? "bg-success" : "bg-danger"}">${s.last_http_status}</span>` : '<span class="text-muted">—</span>'}</td>
          <td>${s.last_response_time_ms !== null && s.last_response_time_ms !== undefined ? `${s.last_response_time_ms} ms` : "—"}</td>
          <td class="small text-secondary">${escapeHtml(formatTime(s.last_checked_at))}</td>
          <td>
            <div class="btn-group btn-group-sm">
              <button class="btn btn-outline-info" title="View Details" onclick="window.MonitoringActions.view(${s.id})"><i class="bi bi-eye"></i></button>
              <button class="btn btn-outline-primary" title="Check Now" onclick="window.MonitoringActions.checkNow(${s.id})"><i class="bi bi-arrow-clockwise"></i></button>
              <button class="btn btn-outline-secondary" title="Edit" onclick="window.MonitoringActions.openEdit(${s.id})"><i class="bi bi-pencil"></i></button>
              <button class="btn btn-outline-danger" title="Delete" onclick="window.MonitoringActions.remove(${s.id}, '${escapeHtml(s.name)}')"><i class="bi bi-trash"></i></button>
            </div>
          </td>
        </tr>`
        )
        .join("");
    } catch {
      tbody.innerHTML = `<tr><td colspan="7" class="text-danger text-center py-4">Failed to load websites.</td></tr>`;
    }
  }

  window.MonitoringActions = {
    async checkNow(id) {
      showToast("Monitoring", "Running live HTTP health check...", "info");
      const res = await fetch(`/api/websites/${id}/check`, { method: "POST" });
      if (res.ok) {
        const data = await res.json();
        const st = data.website?.status;
        showToast(
          "Check Completed",
          `${data.website?.name}: ${st === "healthy" ? "Healthy" : "Down"}`,
          st === "healthy" ? "success" : "error"
        );
      } else {
        showToast("Check Error", "Failed to run health check.", "error");
      }
      loadWebsites();
      refreshNotifications();
    },

    async view(id) {
      const modalEl = document.getElementById("viewWebsiteModal");
      const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
      document.getElementById("viewSiteBody").innerHTML = "Loading details...";
      modal.show();

      const res = await fetch(`/api/websites/${id}`);
      if (!res.ok) {
        document.getElementById("viewSiteBody").innerHTML = '<div class="text-danger">Failed to load website details.</div>';
        return;
      }
      const { website, history } = await res.json();
      document.getElementById("viewSiteTitle").textContent = `${website.name} (${website.url})`;
      const rows = (history || [])
        .map(
          (h) => `
        <tr>
          <td class="small">${escapeHtml(formatTime(h.checked_at))}</td>
          <td>${h.status === "healthy" ? '<span class="status-badge badge-green">Healthy</span>' : '<span class="status-badge badge-red">Down</span>'}</td>
          <td>${h.http_status_code || "—"}</td>
          <td>${h.response_time_ms !== null ? `${h.response_time_ms} ms` : "—"}</td>
          <td class="small text-secondary">${escapeHtml(h.error_message || "OK")}</td>
        </tr>`
        )
        .join("");

      document.getElementById("viewSiteBody").innerHTML = `
        <div class="mb-3 d-flex flex-wrap gap-3 small">
          <div><strong>Status:</strong> ${statusBadge(website)}</div>
          <div><strong>Interval:</strong> ${website.check_interval}s</div>
          <div><strong>Last Error:</strong> ${escapeHtml(website.last_error_message || "None")}</div>
        </div>
        <h6 class="small text-uppercase text-secondary">Recent Check History</h6>
        <div class="table-responsive">
          <table class="sentinel-table">
            <thead><tr><th>Checked At</th><th>Status</th><th>HTTP</th><th>Latency</th><th>Details</th></tr></thead>
            <tbody>${rows || '<tr><td colspan="5" class="text-center text-secondary py-3">No checks yet.</td></tr>'}</tbody>
          </table>
        </div>`;
    },

    async openEdit(id) {
      const res = await fetch(`/api/websites/${id}`);
      if (!res.ok) return;
      const { website } = await res.json();
      document.getElementById("editSiteId").value = website.id;
      document.getElementById("editSiteName").value = website.name;
      document.getElementById("editSiteUrl").value = website.url;
      document.getElementById("editSiteInterval").value = website.check_interval;
      document.getElementById("editSiteEnabled").checked = Boolean(website.is_enabled);
      bootstrap.Modal.getOrCreateInstance(document.getElementById("editWebsiteModal")).show();
    },

    async remove(id, name) {
      const confirmed = await confirmDialog({
        title: "Delete Monitored Website",
        body: `Remove "${name}" and all of its monitoring history and incidents?`,
        confirmText: "Delete Website",
        confirmClass: "btn-danger",
      });
      if (!confirmed) return;
      const res = await fetch(`/api/websites/${id}`, { method: "DELETE" });
      if (res.ok) {
        showToast("Deleted", `Removed ${name}.`, "info");
        loadWebsites();
      } else {
        showToast("Error", "Could not delete website.", "error");
      }
    },
  };

  document.addEventListener("DOMContentLoaded", () => {
    loadWebsites();
    setInterval(loadWebsites, 7000);

    document.getElementById("addWebsiteForm")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const errBox = document.getElementById("addWebsiteError");
      const btn = document.getElementById("addWebsiteBtn");
      errBox.classList.add("d-none");
      btn.disabled = true;
      btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Checking...';

      try {
        const res = await fetch("/api/websites", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: document.getElementById("siteNameInput").value.trim(),
            url: document.getElementById("siteUrlInput").value.trim(),
            check_interval: Number(document.getElementById("siteIntervalInput").value),
            is_enabled: document.getElementById("siteEnabledInput").checked,
            check_now: true,
          }),
        });
        const data = await res.json();
        if (!res.ok) {
          errBox.textContent = data.error || "Failed to register website.";
          errBox.classList.remove("d-none");
        } else {
          e.target.reset();
          document.getElementById("siteIntervalInput").value = "15";
          document.getElementById("siteEnabledInput").checked = true;
          showToast("Website Registered", `${data.website.name} is now monitored.`, "success");
          loadWebsites();
          refreshNotifications();
        }
      } finally {
        btn.disabled = false;
        btn.innerHTML = '<i class="bi bi-radar me-1"></i>Register &amp; Check Website';
      }
    });

    document.getElementById("editWebsiteForm")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const id = document.getElementById("editSiteId").value;
      const res = await fetch(`/api/websites/${id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: document.getElementById("editSiteName").value.trim(),
          url: document.getElementById("editSiteUrl").value.trim(),
          check_interval: Number(document.getElementById("editSiteInterval").value),
          is_enabled: document.getElementById("editSiteEnabled").checked,
        }),
      });
      const data = await res.json();
      if (res.ok) {
        bootstrap.Modal.getOrCreateInstance(document.getElementById("editWebsiteModal")).hide();
        showToast("Updated", "Website settings saved.", "success");
        loadWebsites();
      } else {
        showToast("Update Error", data.error || "Failed to update website.", "error");
      }
    });

    document.getElementById("checkAllWebsitesBtn")?.addEventListener("click", async () => {
      showToast("Monitoring", "Checking all enabled websites...", "info");
      await fetch("/api/monitoring/check-all", { method: "POST" });
      loadWebsites();
      refreshNotifications();
    });
  });
})();
