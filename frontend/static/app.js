const POLL_INTERVAL_MS = 2000;
const HEALTH_FEEDBACK_MS = 3000;

let pollTimer = null;
let currentIncidents = [];
let selectedIncidentId = null;
let selectedIncidentDetail = null;
let healthFeedbackUntil = 0;
let lastHealthLabel = "";

function getApiUrl(path) {
  const base =
    typeof API_BASE_URL !== "undefined" ? API_BASE_URL.replace(/\/+$/, "") : "";
  if (window.location.origin === base) {
    return path;
  }
  return `${base}${path}`;
}

function renderConnectionStatus(isAvailable) {
  const alertEl = document.getElementById("backend-alert");
  const statusEl = document.getElementById("status");

  if (!isAvailable) {
    healthFeedbackUntil = 0;
    alertEl?.classList.remove("d-none");
    if (statusEl) {
      statusEl.textContent = "Backend indisponibil";
      statusEl.className = "badge text-bg-danger";
    }
    return;
  }

  alertEl?.classList.add("d-none");
  if (!statusEl) return;

  if (Date.now() < healthFeedbackUntil && lastHealthLabel) {
    statusEl.textContent = lastHealthLabel;
    statusEl.className = "badge text-bg-info text-dark";
    return;
  }

  const isMock = typeof USE_MOCK !== "undefined" && USE_MOCK;
  statusEl.textContent = isMock ? "Connected (MOCK)" : "Connected";
  statusEl.className = isMock
    ? "badge text-bg-warning"
    : "badge text-bg-success";
}

function setBackendAvailable(isAvailable) {
  renderConnectionStatus(isAvailable);
}

async function api(path, options = {}) {
  try {
    let data;
    if (typeof USE_MOCK !== "undefined" && USE_MOCK) {
      data = await mockApi(path, options);
    } else {
      const response = await fetch(getApiUrl(path), {
        headers: {
          "Content-Type": "application/json",
          ...(options.headers || {}),
        },
        ...options,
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

function renderSeverityBadge(severity) {
  const sev = String(severity || "low").toLowerCase();
  const map = {
    high: "badge text-bg-danger",
    medium: "badge text-bg-warning text-dark",
    low: "badge text-bg-info text-dark",
  };
  return `<span class="${map[sev] || "badge text-bg-secondary"}">${escapeHtml(sev.toUpperCase())}</span>`;
}

function renderStatusBadge(status) {
  const isResolved = status === "resolved";
  const cls = isResolved
    ? "badge text-bg-success"
    : "badge text-bg-warning text-dark";
  return `<span class="${cls}">${escapeHtml(status || "open")}</span>`;
}

function renderEventSourceBadge(isTest) {
  return isTest
    ? `<span class="badge text-bg-info text-dark">TEST</span>`
    : `<span class="badge text-bg-danger">REAL</span>`;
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
      const id = inc.incident_id;
      const activeClass =
        String(id) === String(selectedIncidentId) ? "active" : "";
      const subtleClass =
        String(id) === String(selectedIncidentId) ? "text-light" : "text-muted";
      return `
        <button
          type="button"
          class="list-group-item list-group-item-action ${activeClass}"
          data-incident-id="${escapeHtml(id)}"
        >
          <div class="d-flex justify-content-between align-items-start gap-2">
            <div class="fw-semibold">${escapeHtml(inc.summary || `Incident #${id}`)}</div>
            <div class="d-flex gap-1 flex-shrink-0">
              ${renderSeverityBadge(inc.severity)}
              ${renderStatusBadge(inc.status)}
            </div>
          </div>
          <div class="small ${subtleClass} mt-1">
            #${escapeHtml(id)} · ${escapeHtml(inc.agent_id || "-")} · Risk: ${escapeHtml(inc.risk_score ?? "-")} · ${escapeHtml(inc.last_seen || inc.first_seen || "")}
          </div>
        </button>
      `;
    })
    .join("");

  listEl.querySelectorAll("[data-incident-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      selectedIncidentId = btn.getAttribute("data-incident-id");
      renderTimeline(currentIncidents);
      await loadIncidentDetail(selectedIncidentId);
    });
  });
}

async function loadIncidentDetail(id) {
  if (!id) {
    renderIncidentDetails(null);
    return;
  }
  try {
    const detail = await api(`/api/incidents/${encodeURIComponent(id)}`);
    selectedIncidentDetail = detail;
    renderIncidentDetails(detail);
  } catch (_) {
    const fallback =
      currentIncidents.find((x) => String(x.incident_id) === String(id)) ||
      null;
    renderIncidentDetails(fallback);
  }
}

function renderIncidentDetails(incident) {
  const detailsEl = document.getElementById("incident-details");
  const resolveBtn = document.getElementById("btn-resolve");

  if (!detailsEl || !resolveBtn) return;

  if (!incident) {
    detailsEl.className = "card-body text-muted";
    detailsEl.textContent =
      "Selectează un incident din timeline pentru a vedea detaliile.";
    resolveBtn.disabled = true;
    return;
  }

  const events = Array.isArray(incident.events) ? incident.events : [];
  const eventsHtml =
    events.length > 0
      ? `<ul class="list-group list-group-flush mt-2 border rounded">
          ${events
            .map(
              (
                ev,
              ) => `<li class="list-group-item small d-flex justify-content-between align-items-center">
                <div>
                  ${renderEventSourceBadge(Boolean(ev.is_test))}
                  <strong class="ms-1">${escapeHtml(ev.event_type || "EVENT")}</strong>
                  <span class="text-muted">(${escapeHtml(ev.document_id || "-")} · ${escapeHtml(ev.source || "-")})</span>
                </div>
                <span class="text-muted">${escapeHtml(ev.timestamp || "")}</span>
              </li>`,
            )
            .join("")}
        </ul>`
      : `<div class="text-muted small mt-2">Evenimentele asociate sunt încărcate din /api/incidents/{id} când sunt disponibile.</div>`;

  detailsEl.className = "card-body";
  detailsEl.innerHTML = `
    <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-3">
      <h5 class="mb-0">${escapeHtml(incident.summary || `Incident #${incident.incident_id}`)}</h5>
      <div class="d-flex gap-2">
        ${renderSeverityBadge(incident.severity)}
        ${renderStatusBadge(incident.status)}
      </div>
    </div>
    <dl class="row mb-3">
      <dt class="col-sm-3">Incident ID</dt>
      <dd class="col-sm-9"><code>${escapeHtml(incident.incident_id)}</code></dd>

      <dt class="col-sm-3">Agent ID</dt>
      <dd class="col-sm-9"><code>${escapeHtml(incident.agent_id || "-")}</code></dd>

      <dt class="col-sm-3">Risk Score</dt>
      <dd class="col-sm-9">${escapeHtml(incident.risk_score ?? "-")}</dd>

      <dt class="col-sm-3">Events</dt>
      <dd class="col-sm-9">${escapeHtml(incident.event_count ?? events.length)}</dd>

      <dt class="col-sm-3">First / Last Seen</dt>
      <dd class="col-sm-9">${escapeHtml(incident.first_seen || "-")} → ${escapeHtml(incident.last_seen || "-")}</dd>
    </dl>
    <div class="p-3 bg-light border rounded">
      <div class="fw-semibold mb-1">Evenimente asociate</div>
      ${eventsHtml}
    </div>
  `;

  resolveBtn.disabled = incident.status === "resolved";
}

async function handleResolveClick() {
  if (!selectedIncidentId) return;
  const resolveBtn = document.getElementById("btn-resolve");
  if (resolveBtn) resolveBtn.disabled = true;

  try {
    await api(
      `/api/incidents/${encodeURIComponent(selectedIncidentId)}/resolve`,
      {
        method: "POST",
      },
    );
    await pollTick();
    await loadIncidentDetail(selectedIncidentId);
  } catch (err) {
    alert(`Eroare la Resolve: ${err.message}`);
    if (resolveBtn) resolveBtn.disabled = false;
  }
}

async function handleHealthTestClick() {
  const btn = document.getElementById("btn-health-test");
  if (btn) btn.disabled = true;

  try {
    const res = await api("/api/health/test", {
      method: "POST",
      body: JSON.stringify({ agent_id: "AGENT-001" }),
    });
    const isMock = typeof USE_MOCK !== "undefined" && USE_MOCK;
    const stateText = res?.status
      ? `Self-test: ${res.status}`
      : "Health Test OK";
    lastHealthLabel = `${stateText}${isMock ? " (MOCK)" : ""}`;
    healthFeedbackUntil = Date.now() + HEALTH_FEEDBACK_MS;
    renderConnectionStatus(true);
    await pollTick();
  } catch (_) {
    healthFeedbackUntil = 0;
    renderConnectionStatus(false);
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function pollTick() {
  try {
    const incidents = await api("/api/incidents");
    renderTimeline(incidents);
    if (selectedIncidentId) {
      await loadIncidentDetail(selectedIncidentId);
    }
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
  document
    .getElementById("btn-resolve")
    ?.addEventListener("click", handleResolveClick);
  document
    .getElementById("btn-health-test")
    ?.addEventListener("click", handleHealthTestClick);
  startPolling();
});