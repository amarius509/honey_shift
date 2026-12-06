const POLL_INTERVAL_MS = 2000;
const HEALTH_FEEDBACK_MS = 3000;

let pollTimer = null;
let currentIncidents = [];
let selectedIncidentId = null;
let selectedIncidentDetail = null;
let healthFeedbackUntil = 0;
let lastHealthLabel = "";
let selectedUsername = null;
let docTrends = {}; // document_id -> document (din GET /api/documents), pentru eticheta trendului
let honeyaiBusyUntil = 0;
const honeyaiOpenRuns = new Set(); // rulări deschise în jurnal (altfel s-ar închide la fiecare reîmprospătare de 2 s)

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
        const httpError = new Error(`HTTP ${response.status}`);
        httpError.httpStatus = response.status;
        throw httpError;
      }
      data = await response.json();
    }

    setBackendAvailable(true);
    return data;
  } catch (err) {
    // backend-ul a răspuns (ex. 404) => e disponibil; fără răspuns => bannerul de eroare
    setBackendAvailable(err.httpStatus !== undefined);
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
            #${escapeHtml(id)} · ${escapeHtml(inc.agent_id || "-")} · Risk: ${escapeHtml(inc.risk_score ?? "-")}${Array.isArray(inc.source_ips) && inc.source_ips.length ? ` · IP: ${escapeHtml(inc.source_ips.join(", "))}` : ""} · ${escapeHtml(inc.last_seen || inc.first_seen || "")}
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
    setExportEnabled(false);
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
                  <div class="mt-1">${renderEventActor(ev)}</div>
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

      <dt class="col-sm-3">Utilizatori</dt>
      <dd class="col-sm-9">${renderUserButtons(events)}</dd>

      <dt class="col-sm-3">IP sursă</dt>
      <dd class="col-sm-9">${renderIncidentIps(incident)}</dd>

      <dt class="col-sm-3">First / Last Seen</dt>
      <dd class="col-sm-9">${escapeHtml(incident.first_seen || "-")} → ${escapeHtml(incident.last_seen || "-")}</dd>
    </dl>
    ${renderRecommendation(incident)}
    ${renderRiskFactors(incident)}
    ${renderMitre(incident)}
    <div class="p-3 bg-light border rounded">
      <div class="fw-semibold mb-1">Evenimente asociate</div>
      ${eventsHtml}
    </div>
  `;

  resolveBtn.disabled = incident.status === "resolved";
  setExportEnabled(true);
}

// ---------- Recomandare de răspuns: incident.recommendation (API_CONTRACT secțiunea 11.3) ----------
// Sistemul doar recomandă; nu există niciun buton care execută acțiunea.
function renderRecommendation(incident) {
  const rec = incident.recommendation;
  if (!rec || !rec.action) {
    return `<div class="p-3 mb-3 border rounded text-muted small">Recomandarea de răspuns nu este disponibilă (backend fără recommendation).</div>`;
  }
  const tone = {
    ISOLATE_HOST: "danger",
    BLOCK_ACCOUNT: "warning",
    MONITOR: "info",
    NONE: "success",
  }[rec.action] || "secondary";
  const reasons = (Array.isArray(rec.reasons) ? rec.reasons : [])
    .map((r) => `<li>${escapeHtml(r)}</li>`)
    .join("");
  const steps = (Array.isArray(rec.steps) ? rec.steps : [])
    .map((x) => `<li>${escapeHtml(x)}</li>`)
    .join("");
  return `
    <div class="p-3 mb-3 border border-${tone} border-2 rounded text-start">
      <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2">
        <div class="fw-semibold">Recomandare de răspuns:
          <span class="badge text-bg-${tone}${tone === "warning" || tone === "info" ? " text-dark" : ""} fs-6">${escapeHtml(rec.label || rec.action)}</span>
        </div>
        <span class="small text-muted">prioritate ${escapeHtml(rec.priority || "-")}</span>
      </div>
      <div class="small fw-semibold">De ce</div>
      <ul class="small mb-2 ps-3">${reasons}</ul>
      <div class="small fw-semibold">Pași sugerați</div>
      <ol class="small mb-2 ps-3">${steps}</ol>
      <div class="small text-muted fst-italic">${escapeHtml(rec.note || "Doar o recomandare: decizia aparține unui om.")}</div>
    </div>`;
}

// ---------- Etichete MITRE ATT&CK: incident.mitre (API_CONTRACT secțiunea 18) ----------
// Mapare ORIENTATIVĂ: arată cu ce tehnici seamănă comportamentul, nu dovedește un atac. Backend-ul trimite și
// `mitre.factors[i]`, aliniat după index cu `risk_factors[i]` (risk_factors rămâne neschimbat).
function mitreUrl(value) {
  // linkurile vin din API: acceptăm doar attack.mitre.org (nu javascript:, nu alt domeniu)
  return typeof value === "string" && value.startsWith("https://attack.mitre.org/") ? value : null;
}

function renderMitreBadge(t) {
  if (!t || !t.id) return "";
  const title = `${t.tactic || "?"}: ${t.name || t.id} (orientativ, MITRE ATT&CK)`;
  const href = mitreUrl(t.url);
  const cls = "badge text-bg-secondary fw-normal text-decoration-none me-1";
  return href
    ? `<a class="${cls}" href="${escapeHtml(href)}" target="_blank" rel="noopener noreferrer" title="${escapeHtml(title)}">${escapeHtml(t.id)}</a>`
    : `<span class="${cls}" title="${escapeHtml(title)}">${escapeHtml(t.id)}</span>`;
}

function renderMitreBadges(list) {
  return Array.isArray(list) && list.length > 0
    ? `<div class="mt-1">${list.map(renderMitreBadge).join("")}</div>`
    : "";
}

function renderMitre(incident) {
  const m = incident.mitre;
  if (!m || !Array.isArray(m.techniques)) {
    return `<div class="p-3 mb-3 border rounded text-muted small">Etichetele MITRE ATT&amp;CK nu sunt disponibile (backend fără mitre).</div>`;
  }
  if (m.techniques.length === 0) {
    return `<div class="p-3 mb-3 border rounded text-muted small">MITRE ATT&amp;CK: nicio tehnică asociată evenimentelor acestui incident.</div>`;
  }
  const chain = (Array.isArray(m.attack_chain) ? m.attack_chain : [])
    .map((c) => {
      const href = mitreUrl(c.url);
      const name = escapeHtml(c.tactic || c.tactic_id || "?");
      const label = href
        ? `<a href="${escapeHtml(href)}" target="_blank" rel="noopener noreferrer" class="text-reset">${name}</a>`
        : name;
      return `<span class="badge text-bg-dark fw-normal">${label}</span>`;
    })
    .join(`<span class="text-muted mx-1">→</span>`);
  const rows = m.techniques
    .map(
      (t) => `<tr>
        <td class="text-nowrap">${renderMitreBadge(t)}</td>
        <td>${escapeHtml(t.name || "")}<div class="text-muted">${escapeHtml(t.tactic || "")}</div></td>
        <td class="text-muted">${(Array.isArray(t.evidence) ? t.evidence : []).map(escapeHtml).join("<br>") || "-"}</td>
      </tr>`,
    )
    .join("");
  return `
    <div class="p-3 mb-3 border rounded text-start">
      <div class="fw-semibold mb-1">MITRE ATT&amp;CK <span class="badge text-bg-warning text-dark fw-normal">orientativ</span></div>
      <div class="small text-muted fst-italic mb-2">${escapeHtml(m.note || "Mapare orientativă: nu dovedește un atac.")}</div>
      <div class="small mb-2"><span class="fw-semibold">Lanț de atac:</span> ${chain}</div>
      <div class="table-responsive">
        <table class="table table-sm small mb-0">
          <thead><tr><th>Tehnică</th><th>Nume / tactică</th><th>Dovezi</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>
    </div>`;
}

// ---------- De ce acest scor: incident.risk_factors (API_CONTRACT secțiunea 11.1) ----------
function renderRiskFactors(incident) {
  const factors = Array.isArray(incident.risk_factors) ? incident.risk_factors : null;
  if (!factors || factors.length === 0) {
    return `<div class="p-3 mb-3 border rounded text-muted small">Explicația scorului nu este disponibilă (backend fără risk_factors).</div>`;
  }
  const mitreFactors = incident.mitre && Array.isArray(incident.mitre.factors) ? incident.mitre.factors : [];
  const total = factors.reduce((sum, f) => sum + (Number(f.points) || 0), 0);
  const items = factors
    .map((f, i) => {
      const pts = Number(f.points) || 0;
      const badgeClass = pts < 0 ? "text-bg-success" : "text-bg-dark";
      const mf = mitreFactors.find((x) => x.index === i) || {};
      const detailRows = Array.isArray(f.details) ? f.details : [];
      const details =
        detailRows.length > 0
          ? `<ul class="mb-0 mt-1 ps-3 text-muted">${detailRows
              .map((d, j) => `<li>${escapeHtml(d)}${renderMitreBadges(Array.isArray(mf.details) ? mf.details[j] : null)}</li>`)
              .join("")}</ul>`
          : "";
      return `<li class="list-group-item small d-flex justify-content-between align-items-start gap-2">
        <div class="text-start">${escapeHtml(f.description || f.code || "")}${renderMitreBadges(mf.techniques)}${details}</div>
        <span class="badge ${badgeClass} flex-shrink-0">${pts > 0 ? "+" : ""}${escapeHtml(pts)}</span>
      </li>`;
    })
    .join("");
  return `
    <div class="p-3 mb-3 bg-light border rounded">
      <div class="fw-semibold mb-1">De ce acest scor
        <span class="text-muted fw-normal">(total ${escapeHtml(total)}, risc afișat ${escapeHtml(incident.risk_score ?? "-")})</span>
      </div>
      <ul class="list-group mt-2">${items}</ul>
    </div>`;
}

// ---------- IP sursă (opțional): sesiune SSH (auditd), pixel canary sau IP blocat de BACKEND-GUARD ----------
// Fără IP: dacă sursa include auditd, accesul a fost local; altfel nu putem ști.
function renderSourceIp(ev) {
  if (ev.source_ip) {
    return `<code title="Adresa de unde s-a conectat / a cerut documentul">${escapeHtml(ev.source_ip)}</code>`;
  }
  const local = String(ev.source || "").includes("auditd");
  return `<span class="text-muted fst-italic" title="${local ? "Acces dintr-o sesiune locală (fără IP remote)" : "IP necunoscut: agentul rulează fără auditd"}">${local ? "local" : "necunoscut"}</span>`;
}

function renderIncidentIps(incident) {
  const ips = Array.isArray(incident.source_ips) ? incident.source_ips : [];
  return ips.length
    ? ips.map((ip) => `<code class="me-1">${escapeHtml(ip)}</code>`).join("")
    : `<span class="text-muted fst-italic">local / necunoscut</span>`;
}

// ---------- Utilizator + proces (completate de agent prin auditd) ----------
function renderEventActor(ev) {
  if (!ev.username && !ev.process_name) {
    return `<span class="text-muted fst-italic">utilizator necunoscut (fără auditd)</span> · IP sursă ${renderSourceIp(ev)}`;
  }
  const user = ev.username
    ? `<button type="button" class="btn btn-link btn-sm p-0 align-baseline" data-username="${escapeHtml(ev.username)}" title="Vezi istoricul utilizatorului">👤 ${escapeHtml(ev.username)}</button>`
    : `<span class="text-muted">utilizator necunoscut</span>`;
  const proc = ev.process_name
    ? ` · proces <code>${escapeHtml(ev.process_name)}</code>`
    : "";
  return `${user}${proc} · IP sursă ${renderSourceIp(ev)}`;
}

function renderUserButtons(events) {
  const users = [
    ...new Set(events.filter((e) => !e.is_test && e.username).map((e) => e.username)),
  ];
  if (users.length === 0) {
    return `<span class="text-muted fst-italic">necunoscut (agentul rulează fără auditd)</span>`;
  }
  return users
    .map(
      (u) =>
        `<button type="button" class="btn btn-sm btn-outline-primary me-1" data-username="${escapeHtml(u)}">👤 ${escapeHtml(u)} · istoric</button>`,
    )
    .join("");
}

// ---------- Istoric utilizator: GET /api/users/{username}/history ----------
function scoreBarClass(severity) {
  return { high: "bg-danger", medium: "bg-warning", low: "bg-info" }[severity] || "bg-secondary";
}

function renderUserHistory(h) {
  const el = document.getElementById("user-history");
  if (!el) return;
  const breakdown = Array.isArray(h.score_breakdown) ? h.score_breakdown : [];
  const incidents = Array.isArray(h.incidents) ? h.incidents : [];
  const events = Array.isArray(h.events) ? h.events : [];
  const badges = (items) =>
    items.length
      ? items.map((x) => `<span class="badge text-bg-secondary me-1">${escapeHtml(x)}</span>`).join("")
      : `<span class="text-muted">-</span>`;

  el.className = "card-body";
  el.innerHTML = `
    <div class="d-flex flex-wrap align-items-center gap-3 mb-3">
      <div class="fs-5 fw-semibold">Scor cumulat: ${escapeHtml(h.cumulative_score)}/100</div>
      ${renderSeverityBadge(h.severity)}
      <div class="progress flex-grow-1" style="min-width:160px;height:14px" role="progressbar" aria-valuenow="${escapeHtml(h.cumulative_score)}" aria-valuemin="0" aria-valuemax="100">
        <div class="progress-bar ${scoreBarClass(h.severity)}" style="width:${Math.max(0, Math.min(100, Number(h.cumulative_score) || 0))}%"></div>
      </div>
    </div>
    <dl class="row mb-3">
      <dt class="col-sm-3">Evenimente / Incidente</dt>
      <dd class="col-sm-9">${escapeHtml(h.event_count)} / ${escapeHtml(h.incident_count)}</dd>
      <dt class="col-sm-3">Prima / ultima activitate</dt>
      <dd class="col-sm-9">${escapeHtml(h.first_seen || "-")} → ${escapeHtml(h.last_seen || "-")}</dd>
      <dt class="col-sm-3">Documente atinse</dt>
      <dd class="col-sm-9">${badges(h.documents || [])}</dd>
      <dt class="col-sm-3">Procese</dt>
      <dd class="col-sm-9">${badges(h.processes || [])}</dd>
      <dt class="col-sm-3">IP sursă</dt>
      <dd class="col-sm-9">${(h.source_ips || []).length ? badges(h.source_ips) : `<span class="text-muted fst-italic">local / necunoscut</span>`}</dd>
    </dl>

    <div class="fw-semibold mb-1">De ce acest scor</div>
    <ul class="list-group mb-3">
      ${breakdown
        .map(
          (b) => `<li class="list-group-item d-flex justify-content-between small">
            <span>${escapeHtml(b.description)}</span>
            <span class="badge text-bg-dark">+${escapeHtml(b.points)}</span>
          </li>`,
        )
        .join("") || `<li class="list-group-item small text-muted">Fără detalii.</li>`}
    </ul>

    <div class="fw-semibold mb-1">Incidente (${incidents.length})</div>
    <div class="list-group mb-3">
      ${incidents
        .map(
          (i) => `<button type="button" class="list-group-item list-group-item-action small" data-history-incident="${escapeHtml(i.incident_id)}">
            <div class="d-flex justify-content-between gap-2">
              <span>#${escapeHtml(i.incident_id)} · ${escapeHtml(i.summary || "")}</span>
              <span class="d-flex gap-1 flex-shrink-0">${renderSeverityBadge(i.severity)}${renderStatusBadge(i.status)}</span>
            </div>
          </button>`,
        )
        .join("") || `<div class="list-group-item small text-muted">Niciun incident.</div>`}
    </div>

    <div class="fw-semibold mb-1">Evenimente (cele mai noi ${events.length})</div>
    <ul class="list-group">
      ${events
        .map(
          (ev) => `<li class="list-group-item small d-flex justify-content-between align-items-center">
            <div>
              <strong>${escapeHtml(ev.event_type || "EVENT")}</strong>
              <span class="text-muted">(${escapeHtml(ev.document_id || "-")} · ${escapeHtml(ev.source || "-")})</span>
              ${ev.process_name ? ` · <code>${escapeHtml(ev.process_name)}</code>` : ""}
              · IP sursă ${renderSourceIp(ev)}
            </div>
            <span class="text-muted">${escapeHtml(ev.timestamp || "")}</span>
          </li>`,
        )
        .join("") || `<li class="list-group-item small text-muted">Niciun eveniment.</li>`}
    </ul>
  `;
}

async function loadUserHistory(username) {
  const sectionEl = document.getElementById("user-history-section");
  const nameEl = document.getElementById("user-history-name");
  const bodyEl = document.getElementById("user-history");
  if (!username || !sectionEl || !bodyEl) return;
  sectionEl.classList.remove("d-none");
  if (nameEl) nameEl.textContent = username;
  try {
    const history = await api(
      `/api/users/${encodeURIComponent(username)}/history?limit=20`,
    );
    if (username !== selectedUsername) return; // utilizatorul s-a schimbat între timp
    renderUserHistory(history);
  } catch (err) {
    if (username !== selectedUsername) return;
    bodyEl.className = "card-body text-muted";
    bodyEl.textContent =
      err.httpStatus === 404
        ? "Niciun eveniment real găsit pentru acest utilizator."
        : "Istoricul nu poate fi încărcat acum (backend indisponibil).";
  }
}

function selectUser(username) {
  selectedUsername = username;
  const bodyEl = document.getElementById("user-history");
  if (bodyEl) {
    bodyEl.className = "card-body text-muted";
    bodyEl.textContent = "Se încarcă...";
  }
  loadUserHistory(username);
  document
    .getElementById("user-history-section")
    ?.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function closeUserHistory() {
  selectedUsername = null;
  document.getElementById("user-history-section")?.classList.add("d-none");
}

function handleDocumentClick(event) {
  const userBtn = event.target.closest("[data-username]");
  if (userBtn) {
    selectUser(userBtn.getAttribute("data-username"));
    return;
  }
  const incBtn = event.target.closest("[data-history-incident]");
  if (incBtn) {
    selectedIncidentId = incBtn.getAttribute("data-history-incident");
    renderTimeline(currentIncidents);
    loadIncidentDetail(selectedIncidentId);
    document.getElementById("incident-details")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
}

// ---------- Export raport incident: GET /api/incidents/{id}/report?format=md|pdf (API_CONTRACT 11.2) ----------
function setExportEnabled(enabled) {
  ["btn-export-md", "btn-export-pdf"].forEach((id) => {
    const btn = document.getElementById(id);
    if (btn) btn.disabled = !enabled;
  });
}

function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// Doar pentru modul MOCK: raport Markdown minimal construit în browser (nu este raportul real din backend).
function buildMockReport(incident) {
  const events = Array.isArray(incident.events) ? incident.events : [];
  const factors = Array.isArray(incident.risk_factors) ? incident.risk_factors : [];
  return [
    `# Raport incident #${incident.incident_id} (MOCK)`,
    "",
    "> Raport MOCK generat în browser, nu de backend.",
    "",
    `- Stare: ${incident.status}`,
    `- Severitate: ${incident.severity}`,
    `- Scor de risc: ${incident.risk_score}`,
    "",
    "## Recomandare de răspuns",
    incident.recommendation ? `- ${incident.recommendation.label} (prioritate ${incident.recommendation.priority})` : "- indisponibilă",
    "",
    "## De ce acest scor",
    ...factors.map((f) => `- ${f.points >= 0 ? "+" : ""}${f.points} ${f.description}`),
    "",
    "## MITRE ATT&CK (orientativ, MOCK)",
    ...((incident.mitre && incident.mitre.techniques) || []).map((t) => `- ${t.id} ${t.name} (${t.tactic})`),
    "",
    "## Cronologie",
    ...events.map((e) => `- ${e.timestamp} ${e.event_type} ${e.document_id} (${e.username || "-"} / ${e.process_name || "-"} / IP ${e.source_ip || "local sau necunoscut"})`),
    "",
  ].join("\n");
}

async function handleExportClick(format) {
  if (!selectedIncidentId) return;
  const id = selectedIncidentId;
  const isMock = typeof USE_MOCK !== "undefined" && USE_MOCK;
  try {
    if (isMock) {
      if (format !== "md") {
        alert("În modul MOCK este disponibil doar exportul .md. PDF-ul vine din backend-ul real.");
        return;
      }
      downloadBlob(
        new Blob([buildMockReport(selectedIncidentDetail || {})], { type: "text/markdown" }),
        `honeyshare-incident-${id}-MOCK.md`,
      );
      return;
    }
    const response = await fetch(
      getApiUrl(`/api/incidents/${encodeURIComponent(id)}/report?format=${format}`),
    );
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }
    setBackendAvailable(true);
    downloadBlob(await response.blob(), `honeyshare-incident-${id}.${format}`);
  } catch (err) {
    if (err.message.startsWith("HTTP")) {
      alert(`Raportul nu a putut fi generat: ${err.message}`);
    } else {
      setBackendAvailable(false);
    }
  }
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

async function handleNotifyTestClick() {
  const btn = document.getElementById("btn-notify-test");
  if (btn) btn.disabled = true;
  const texts = {
    sent: "Alertă de test trimisă pe Telegram",
    not_configured: "Telegram nu e configurat (vezi .env)",
    failed: "Trimiterea pe Telegram a eșuat",
    rate_limited: "Prea repede, așteaptă câteva secunde",
  };
  try {
    const res = await api("/api/notifications/test", { method: "POST" });
    lastHealthLabel = texts[res?.status] || `Telegram: ${res?.status}`;
    healthFeedbackUntil = Date.now() + 5000;
    renderConnectionStatus(true);
  } catch (_) {
    lastHealthLabel = "Alerta de test nu e disponibilă";
    healthFeedbackUntil = Date.now() + 5000;
    renderConnectionStatus(true);
  } finally {
    if (btn) btn.disabled = false;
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


// ---------- HoneyHealth: GET /api/health + GET /api/stats + GET /api/agents (API_CONTRACT secțiunile 9-10) ----------
function healthBadgeClass(value) {
  const v = String(value || "").toUpperCase();
  if (["VERIFIED", "ONLINE", "PASSED", "PRESENT"].includes(v)) return "text-bg-success";
  if (["DEGRADED", "MISSING", "FAILED", "OFFLINE"].includes(v)) return "text-bg-danger";
  if (["PENDING"].includes(v)) return "text-bg-info text-dark";
  return "text-bg-secondary";
}

function healthBadge(value) {
  return `<span class="badge ${healthBadgeClass(value)}">${escapeHtml(String(value || "-").toUpperCase())}</span>`;
}

function renderHealth(health, stats, agents) {
  const panel = document.getElementById("health-panel");
  const protEl = document.getElementById("health-protection");
  if (!panel || !protEl) return;
  protEl.className = `badge ${healthBadgeClass(health.protection_status)}`;
  protEl.textContent = health.protection_status || "UNVERIFIED";
  const docs = Array.isArray(health.documents) ? health.documents : [];
  const agent = Array.isArray(agents) && agents.length ? agents[0] : null;
  const docRows = docs.length
    ? docs.map((d) => `<tr><td><code>${escapeHtml(d.document_id)}</code></td><td>${escapeHtml(d.filename)}${trendBadge(docTrends[d.document_id])}</td>
        <td>${healthBadge(d.availability)}</td><td>${healthBadge(d.integrity_status)}</td></tr>`).join("")
    : `<tr><td colspan="4" class="text-muted">Niciun document-capcană. Creează unul: POST /api/documents.</td></tr>`;
  panel.innerHTML = `
    <div class="d-flex flex-wrap gap-4 mb-2">
      <div>Agent: ${healthBadge(health.agent_status)}${agent ? ` <span class="text-muted">${escapeHtml(agent.hostname)} · monitor ${agent.monitor_running ? "pornit" : "oprit"} · ${escapeHtml(agent.tracked_files)} fișiere</span>` : ""}</div>
      <div>Ultimul self-test: ${healthBadge(health.last_test_status)}</div>
      ${stats ? `<div>Documente: <strong>${escapeHtml(stats.total_documents)}</strong> · Evenimente reale: <strong>${escapeHtml(stats.total_events)}</strong> · Incidente deschise: <strong>${escapeHtml(stats.open_incidents)}</strong> · Rezolvate: <strong>${escapeHtml(stats.resolved_incidents)}</strong></div>` : ""}
    </div>
    <table class="table table-sm mb-1">
      <thead><tr><th>ID</th><th>Fișier</th><th>Disponibilitate</th><th>Integritate (SHA-256)</th></tr></thead>
      <tbody>${docRows}</tbody>
    </table>
    <div class="text-muted">Un agent ONLINE nu înseamnă protecție verificată: VERIFIED cere self-test reușit și documente verificate.</div>`;
}

async function loadHealth() {
  try {
    const [health, stats, agents, documents] = await Promise.all([
      api("/api/health"),
      api("/api/stats").catch(() => null),
      api("/api/agents").catch(() => null),
      api("/api/documents").catch(() => null),
    ]);
    docTrends = {};
    (Array.isArray(documents) ? documents : []).forEach((d) => { docTrends[d.document_id] = d; });
    renderHealth(health, stats, agents);
  } catch (_) {
    // Bannerul „Backend indisponibil” este gestionat în api()
  }
}

// ---------- Coverage proof: GET /api/health/coverage (API_CONTRACT secțiunea 17) ----------
const COVERAGE_STATUS_TEXT = {
  proven: ["text-bg-success", "DOVEDIT"],
  partial: ["text-bg-warning text-dark", "PARȚIAL"],
  stale: ["text-bg-warning text-dark", "EXPIRAT"],
  failed: ["text-bg-danger", "PICAT"],
  unproven: ["text-bg-secondary", "NEDOVEDIT"],
  observed: ["text-bg-info text-dark", "OBSERVAT"],
};

function coverageStatusBadge(status) {
  const [cls, text] = COVERAGE_STATUS_TEXT[status] || ["text-bg-secondary", String(status || "-").toUpperCase()];
  return `<span class="badge ${cls}">${escapeHtml(text)}</span>`;
}

function formatProofTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? escapeHtml(iso) : d.toLocaleString("ro-RO");
}

function formatAge(seconds) {
  if (seconds === null || seconds === undefined) return "";
  if (seconds < 90) return `acum ${seconds} s`;
  if (seconds < 5400) return `acum ${Math.round(seconds / 60)} min`;
  return `acum ${Math.round(seconds / 3600)} h`;
}

function renderCoverage(cov) {
  const panel = document.getElementById("coverage-panel");
  const pctEl = document.getElementById("coverage-percent");
  const statusEl = document.getElementById("coverage-status");
  if (!panel || !pctEl || !statusEl) return;
  const pct = Number(cov.coverage_percent) || 0;
  pctEl.className = `badge ${healthBadgeClass(cov.status)}`;
  pctEl.textContent = `${pct}%`;
  statusEl.className = `badge ${healthBadgeClass(cov.status)}`;
  statusEl.textContent = cov.status || "UNVERIFIED";
  const barClass = cov.status === "VERIFIED" ? "bg-success" : cov.status === "DEGRADED" ? "bg-danger" : "bg-secondary";
  const checks = Array.isArray(cov.checks) ? cov.checks : [];
  const checkRows = checks.map((c) => `<tr>
      <td>${escapeHtml(c.label)}${c.required ? "" : ' <span class="text-muted">(opțional)</span>'}</td>
      <td>${coverageStatusBadge(c.status)}</td>
      <td>${c.proven_at ? `${escapeHtml(formatProofTime(c.proven_at))} <span class="text-muted">${escapeHtml(formatAge(c.age_seconds))}</span>` : "—"}</td>
      <td class="text-muted">${escapeHtml(c.detail)}</td></tr>`).join("");
  const missing = Array.isArray(cov.missing) ? cov.missing : [];
  const missingHtml = missing.length
    ? `<div class="alert alert-warning py-2 mb-2"><strong>Ce lipsește pentru 100%:</strong> ${missing.map((m) => escapeHtml(m.label)).join("; ")}.</div>`
    : `<div class="alert alert-success py-2 mb-2">Toate verificările obligatorii sunt dovedite recent.</div>`;
  const docs = cov.documents || {};
  const history = Array.isArray(cov.test_history) ? cov.test_history : [];
  const historyRows = history.length
    ? history.map((t) => `<tr>
        <td><code>${escapeHtml(String(t.test_id).slice(0, 8))}</code> <span class="badge text-bg-info text-dark">TEST</span></td>
        <td>${healthBadge(t.status)}</td>
        <td>${escapeHtml(formatProofTime(t.created_at))}</td>
        <td>${(t.proven_event_types || []).map((x) => `<span class="badge text-bg-success">${escapeHtml(x)}</span>`).join(" ")}
            ${(t.missing_event_types || []).map((x) => `<span class="badge text-bg-danger">${escapeHtml(x)}</span>`).join(" ")}</td></tr>`).join("")
    : `<tr><td colspan="4" class="text-muted">Niciun self-test încă. Apasă „Run Health Test”.</td></tr>`;
  const ttlH = cov.proof_ttl_seconds >= 3600 ? `${Math.round(cov.proof_ttl_seconds / 3600)} h` : `${cov.proof_ttl_seconds} s`;
  const limits = (cov.limitations || []).map((l) => `<li>${escapeHtml(l)}</li>`).join("");
  panel.innerHTML = `
    <div class="progress mb-2" style="height: 1.25rem;" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100">
      <div class="progress-bar ${barClass}" style="width: ${pct}%">${pct}% acoperire dovedită</div>
    </div>
    <div class="d-flex flex-wrap gap-4 mb-2">
      <div>Ultimul self-test: <strong>${escapeHtml(formatProofTime(cov.last_test_at))}</strong></div>
      <div>Ultima dovadă de detecție: <strong>${escapeHtml(formatProofTime(cov.last_proof_at))}</strong></div>
      <div>Documente verificate acum: <strong>${escapeHtml(docs.verified_now ?? 0)}/${escapeHtml(docs.total ?? 0)}</strong>
        · în ultimele ${escapeHtml(ttlH)}: <strong>${escapeHtml(docs.verified_in_ttl ?? 0)}</strong></div>
    </div>
    ${missingHtml}
    <table class="table table-sm mb-2">
      <thead><tr><th>Verificare</th><th>Stare</th><th>Ultima dovadă</th><th>Detalii</th></tr></thead>
      <tbody>${checkRows}</tbody>
    </table>
    <details class="mb-2"><summary>Istoric self-testuri (marcate TEST, separate de incidentele reale)</summary>
      <table class="table table-sm mt-2 mb-0">
        <thead><tr><th>Test</th><th>Rezultat</th><th>Pornit</th><th>Tipuri de detecție primite</th></tr></thead>
        <tbody>${historyRows}</tbody>
      </table>
    </details>
    <details><summary>Limite</summary><ul class="mb-0">${limits}</ul></details>`;
}

async function loadCoverage() {
  try {
    renderCoverage(await api("/api/health/coverage"));
  } catch (_) {
    const panel = document.getElementById("coverage-panel");
    if (panel) panel.textContent = "Coverage proof indisponibil (backend vechi sau oprit).";
  }
}

// ---------- HoneyAI: GET /api/honeyai/{status,trends,runs} + POST /api/honeyai/regenerate (API_CONTRACT secțiunea 20) ----------
function trendBadge(doc) {
  if (!doc || !doc.trend_label) return "";
  return ` <span class="badge text-bg-info text-dark" title="${escapeHtml(doc.trend_source || "")}">${escapeHtml(doc.trend_label)}</span>`;
}

const VERIFICATION_TEXT = {
  passed: ["text-bg-success", "verificat"],
  pending: ["text-bg-warning text-dark", "în așteptare"],
  failed: ["text-bg-danger", "eșuat"],
};

function verificationBadge(v) {
  if (!v) return "";
  const [cls, text] = VERIFICATION_TEXT[v] || ["text-bg-secondary", v];
  return `<span class="badge ${cls}">${escapeHtml(text)}</span>`;
}

function renderHoneyAI(status, trends, runs, docs) {
  const panel = document.getElementById("honeyai-panel");
  const llmEl = document.getElementById("honeyai-llm");
  const btn = document.getElementById("btn-honeyai-regenerate");
  if (!panel || !llmEl) return;
  const eff = (status && status.llm && status.llm.effective) || "faker";
  const isAi = eff !== "faker";
  llmEl.className = `badge ${isAi ? "text-bg-success" : "text-bg-secondary"}`;
  llmEl.textContent = isAi ? `AI local: ${eff}` : "Fără AI: Faker";
  llmEl.title = status && status.llm && status.llm.ollama ? status.llm.ollama.detail : "";
  const running = !!(status && status.running);
  if (btn) {
    btn.disabled = running || Date.now() < honeyaiBusyUntil;
    btn.textContent = running ? "Rulează..." : "Regenerează acum";
  }
  const p = (status && status.profile) || {};
  const trendRows = ((trends && trends.trends) || []).map((t) => `<tr>
      <td>${escapeHtml(t.label)}<div class="text-muted">${escapeHtml(t.description)}</div></td>
      <td>${(t.sources || []).map((s) => `<span class="badge text-bg-light border">${escapeHtml(s)}</span>`).join(" ")}</td>
      <td class="text-center">${escapeHtml(t.active_documents)}</td>
      <td class="text-center">${escapeHtml(t.touches)}</td></tr>`).join("");
  const traps = (docs || []).filter((d) => d.origin === "honeyai");
  const trapRows = traps.length
    ? traps.map((d) => `<tr><td><code>${escapeHtml(d.document_id)}</code></td><td>${escapeHtml(d.filename)}</td>
        <td>${trendBadge(d)}</td><td><code>${escapeHtml(d.generator || "-")}</code></td></tr>`).join("")
    : `<tr><td colspan="4" class="text-muted">Nicio capcană HoneyAI încă. Apasă „Regenerează acum”.</td></tr>`;
  const runList = (runs || []).slice(0, 5).map((r) => {
    const items = (r.items || []).map((i) => `<tr>
        <td>${escapeHtml(i.action)}</td><td><code>${escapeHtml(i.document_id || "-")}</code></td>
        <td>${escapeHtml(i.filename || "")}</td><td>${escapeHtml(i.trend_label || "")}</td>
        <td>${verificationBadge(i.verification)}</td><td class="text-muted">${escapeHtml(i.detail || "")}</td></tr>`).join("");
    const cls = r.status === "ok" ? "text-bg-success" : r.status === "partial" ? "text-bg-warning text-dark" : "text-bg-danger";
    const created = (r.items || []).filter((i) => i.action === "created").length;
    const retired = (r.items || []).filter((i) => i.action === "retired").length;
    return `<details class="mb-1" data-run="${escapeHtml(r.run_id)}"${honeyaiOpenRuns.has(r.run_id) ? " open" : ""}><summary><span class="badge ${cls}">${escapeHtml(r.status)}</span>
        ${escapeHtml(r.started_at)} · ${escapeHtml(r.trigger)} · <code>${escapeHtml(r.generator || "-")}</code>
        · ${created} create, ${retired} retrase</summary>
        <div class="text-muted">Trenduri: ${escapeHtml((r.trends || []).join(", ") || "-")} · sursă: ${escapeHtml(r.trends_source || "-")} · ${escapeHtml(r.llm_detail || "")}</div>
        <table class="table table-sm mb-2"><thead><tr><th>Acțiune</th><th>ID</th><th>Fișier</th><th>Trend</th><th>HoneyHealth</th><th>Detalii</th></tr></thead>
        <tbody>${items}</tbody></table></details>`;
  }).join("") || '<div class="text-muted">Nicio rulare încă.</div>';
  panel.innerHTML = `
    <div class="mb-2">Profil: <strong>${escapeHtml(p.company || "-")}</strong> · ${escapeHtml(p.domain || "-")}
      · departamente: ${escapeHtml((p.departments || []).join(", "))}
      · capcane HoneyAI active: <strong>${escapeHtml(status ? status.active_traps : 0)}</strong> / ${escapeHtml(status ? status.max_traps : "-")}
      · rotire ~${Math.round(((status && status.replace_fraction) || 0) * 100)}% la fiecare rulare (cron: duminică 03:00)</div>
    <div class="fw-semibold mt-2">Trenduri curente <span class="text-muted fw-normal">(sursă: ${escapeHtml((trends && trends.source) || "-")}, revizuit ${escapeHtml((trends && trends.reviewed) || "-")})</span></div>
    <table class="table table-sm mb-2"><thead><tr><th>Trend</th><th>Sursa trendului</th><th class="text-center">Capcane</th><th class="text-center">Atingeri reale</th></tr></thead>
      <tbody>${trendRows}</tbody></table>
    <div class="fw-semibold">Capcane HoneyAI active</div>
    <table class="table table-sm mb-2"><thead><tr><th>ID</th><th>Fișier</th><th>Eticheta trendului</th><th>Generator</th></tr></thead>
      <tbody>${trapRows}</tbody></table>
    <div class="fw-semibold">Jurnal de audit</div>${runList}
    <div class="mt-1">Conținutul este 100% fictiv și verificat automat (fără date reale, fără cod executabil).</div>`;
}

async function loadHoneyAI() {
  try {
    const [status, trends, runs, docs] = await Promise.all([
      api("/api/honeyai/status"),
      api("/api/honeyai/trends"),
      api("/api/honeyai/runs"),
      api("/api/documents"),
    ]);
    renderHoneyAI(status, trends, runs, docs);
  } catch (_) {
    // backend vechi fără HoneyAI sau indisponibil: bannerul e gestionat în api()
  }
}

async function handleHoneyAIRegenerateClick() {
  const btn = document.getElementById("btn-honeyai-regenerate");
  if (btn) btn.disabled = true;
  honeyaiBusyUntil = Date.now() + 4000;
  try {
    await api("/api/honeyai/regenerate", { method: "POST" });
  } catch (err) {
    if (err.httpStatus !== 409) alert("Nu am putut porni HoneyAI: " + (err.message || err));
  }
  loadHoneyAI();
}

async function pollTick() {
  loadHealth();
  loadCoverage();
  loadHoneyAI();
  try {
    const incidents = await api("/api/incidents");
    renderTimeline(incidents);
    if (selectedIncidentId) {
      await loadIncidentDetail(selectedIncidentId);
    }
    if (selectedUsername) {
      await loadUserHistory(selectedUsername);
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

document.addEventListener("toggle", (e) => {
  const d = e.target;
  if (d && d.matches && d.matches("details[data-run]")) {
    if (d.open) honeyaiOpenRuns.add(d.dataset.run); else honeyaiOpenRuns.delete(d.dataset.run);
  }
}, true);

document.addEventListener("DOMContentLoaded", () => {
  document
    .getElementById("btn-resolve")
    ?.addEventListener("click", handleResolveClick);
  document
    .getElementById("btn-health-test")
    ?.addEventListener("click", handleHealthTestClick);
  document
    .getElementById("btn-honeyai-regenerate")
    ?.addEventListener("click", handleHoneyAIRegenerateClick);
  document
    .getElementById("btn-notify-test")
    ?.addEventListener("click", handleNotifyTestClick);
  document
    .getElementById("btn-export-md")
    ?.addEventListener("click", () => handleExportClick("md"));
  document
    .getElementById("btn-export-pdf")
    ?.addEventListener("click", () => handleExportClick("pdf"));
  document
    .getElementById("btn-close-history")
    ?.addEventListener("click", closeUserHistory);
  document.addEventListener("click", handleDocumentClick);
  startPolling();
});