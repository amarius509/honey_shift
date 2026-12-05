const POLL_INTERVAL_MS = 2000;
let pollTimer = null;
let currentIncidents = [];
let selectedIncidentId = null;

function setBackendAvailable(isAvailable) {
  const alertEl = document.getElementById("backend-alert");
  const statusEl = document.getElementById("status");

  if (isAvailable) {
    alertEl?.classList.add("d-none");
    if (statusEl) {
      statusEl.textContent = USE_MOCK ? "Connected (MOCK)" : "Connected";
      statusEl.className = USE_MOCK ? "badge text-bg-warning" : "badge text-bg-success";
    }
  } else {
    alertEl?.classList.remove("d-none");
    if (statusEl) {
      statusEl.textContent = "Backend indisponibil";
      statusEl.className = "badge text-bg-danger";
    }
  }
}

async function api(path, options = {}) {
  try {
    let data;
    if (typeof USE_MOCK !== "undefined" && USE_MOCK) {
      data = await mockApi(path, options);
    } else {
      const response = await fetch(path, {
        headers: { "Content-Type": "application/json", ...(options.headers || {}) },
        ...options
      });
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }
      data = await response.json();
    }

    setBackendAvailable(true);
    return data;
  } catch (err) {
    setBackendAvailable(false);
    throw err;
  }
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function renderSourceBadge(sourceType) {
  const isTest = sourceType === "test";
  const cls = isTest ? "badge text-bg-info text-dark" : "badge text-bg-danger";
  const label = isTest ? "TEST" : "REAL";
  return `<span class="${cls}">${label}</span>`;
}

function renderStatusBadge(status) {
  const isResolved = status === "resolved";
  const cls = isResolved ? "badge text-bg-success" : "badge text-bg-warning text-dark";
  return `<span class="${cls}">${escapeHtml(status || "open")}</span>`;
}

function renderTimeline(incidents) {
  currentIncidents = Array.isArray(incidents) ? incidents : [];
  const listEl = document.getElementById("timeline-list");
  const countEl = document.getElementById("incidents-count");

  if (countEl) {
    countEl.textContent = String(currentIncidents.length);
  }

  if (!listEl) return;

  if (currentIncidents.length === 0) {
    listEl.innerHTML = `<div class="list-group-item text-muted">Niciun incident disponibil.</div>`;
    renderIncidentDetails(null);
    return;
  }

  listEl.innerHTML = currentIncidents
    .map((inc) => {
      const activeClass = inc.id === selectedIncidentId ? "active" : "";
      const subtleClass = inc.id === selectedIncidentId ? "text-light" : "text-muted";
      return `
        <button
          type="button"
          class="list-group-item list-group-item-action ${activeClass}"
          data-incident-id="${escapeHtml(inc.id)}"
        >
          <div class="d-flex justify-content-between align-items-start gap-2">
            <div class="fw-semibold">${escapeHtml(inc.title || inc.id)}</div>
            <div class="d-flex gap-1 flex-shrink-0">
              ${renderSourceBadge(inc.source_type)}
              ${renderStatusBadge(inc.status)}
            </div>
          </div>
          <div class="small ${subtleClass} mt-1">
            ${escapeHtml(inc.id)} · ${escapeHtml(inc.host || "-")} · ${escapeHtml(inc.timestamp || "")}
          </div>
        </button>
      `;
    })
    .join("");

  listEl.querySelectorAll("[data-incident-id]").forEach((btn) => {
    btn.addEventListener("click", () => {
      selectedIncidentId = btn.getAttribute("data-incident-id");
      renderTimeline(currentIncidents);
      const selected = currentIncidents.find((x) => x.id === selectedIncidentId) || null;
      renderIncidentDetails(selected);
    });
  });

  if (selectedIncidentId) {
    const selected = currentIncidents.find((x) => x.id === selectedIncidentId) || null;
    renderIncidentDetails(selected);
  }
}

function renderIncidentDetails(incident) {
  const detailsEl = document.getElementById("incident-details");
  const resolveBtn = document.getElementById("btn-resolve");

  if (!detailsEl || !resolveBtn) return;

  if (!incident) {
    detailsEl.className = "card-body text-muted";
    detailsEl.textContent = "Selectează un incident din timeline pentru a vedea detaliile.";
    resolveBtn.disabled = true;
    return;
  }

  detailsEl.className = "card-body";
  detailsEl.innerHTML = `
    <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-3">
      <h5 class="mb-0">${escapeHtml(incident.title || incident.id)}</h5>
      <div class="d-flex gap-2">
        ${renderSourceBadge(incident.source_type)}
        ${renderStatusBadge(incident.status)}
      </div>
    </div>
    <dl class="row mb-3">
      <dt class="col-sm-3">ID</dt>
      <dd class="col-sm-9"><code>${escapeHtml(incident.id)}</code></dd>

      <dt class="col-sm-3">Tip sursă</dt>
      <dd class="col-sm-9">${escapeHtml(incident.source_type || "real")}</dd>

      <dt class="col-sm-3">Severitate</dt>
      <dd class="col-sm-9">${escapeHtml(incident.severity || "-")}</dd>

      <dt class="col-sm-3">Host / IP</dt>
      <dd class="col-sm-9">${escapeHtml(incident.host || "-")} (${escapeHtml(incident.src_ip || "-")})</dd>

      <dt class="col-sm-3">Timestamp</dt>
      <dd class="col-sm-9">${escapeHtml(incident.timestamp || "-")}</dd>
    </dl>
    <div class="p-3 bg-light border rounded">
      <div class="fw-semibold mb-1">Detalii</div>
      <div>${escapeHtml(incident.details || "Fără detalii suplimentare.")}</div>
    </div>
  `;

  resolveBtn.disabled = incident.status === "resolved";
}

async function handleResolveClick() {
  if (!selectedIncidentId) return;
  const resolveBtn = document.getElementById("btn-resolve");
  if (resolveBtn) resolveBtn.disabled = true;

  try {
    await api(`/api/incidents/${encodeURIComponent(selectedIncidentId)}/resolve`, {
      method: "POST"
    });
    await pollTick();
  } catch (err) {
    alert(`Eroare la Resolve: ${err.message}`);
    if (resolveBtn) resolveBtn.disabled = false;
  }
}

async function handleHealthTestClick() {
  const statusEl = document.getElementById("status");
  try {
    const res = await api("/api/health/test", { method: "POST" });
    if (statusEl) {
      const stateText = res?.status || (res?.ok ? "HEALTH TEST OK" : "OK");
      statusEl.textContent = `${stateText}${USE_MOCK ? " (MOCK)" : ""}`;
      statusEl.className = "badge text-bg-info text-dark";
    }
    await pollTick();
  } catch (err) {
    if (statusEl) {
      statusEl.textContent = "Health Test failed";
      statusEl.className = "badge text-bg-danger";
    }
  }
}

async function pollTick() {
  try {
    const incidents = await api("/api/incidents");
    renderTimeline(incidents);
  } catch (_) {
    // Bannerul „Backend indisponibil” este gestionat în api()
  }
}

function startPolling() {
  if (pollTimer) clearInterval(pollTimer);
  pollTick();
  pollTimer = setInterval(pollTick, POLL_INTERVAL_MS);
}

document.addEventListener("DOMContentLoaded", () => {
  document.getElementById("btn-resolve")?.addEventListener("click", handleResolveClick);
  document.getElementById("btn-health-test")?.addEventListener("click", handleHealthTestClick);
  startPolling();
});