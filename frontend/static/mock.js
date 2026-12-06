// Mock activ DOAR cu ?mock=1 in URL (ex: http://127.0.0.1:5000/?mock=1) - fallback pentru demo fara backend.
// Implicit dashboard-ul foloseste backend-ul real, de pe acelasi server care il serveste.
const USE_MOCK = new URLSearchParams(window.location.search).has("mock");
// Gol = aceeasi origine ca pagina. Pentru frontend servit separat: "http://<ip>:5000"
const API_BASE_URL = "";

// MOCK: aceeasi forma ca `incident.mitre` din backend (API_CONTRACT sectiunea 18), doar pentru ?mock=1
const MOCK_MITRE_CATALOG = {
  T1083: ["File and Directory Discovery", "Discovery", "TA0007"],
  T1005: ["Data from Local System", "Collection", "TA0009"],
  "T1059.006": ["Command and Scripting Interpreter: Python", "Execution", "TA0002"],
  "T1565.001": ["Data Manipulation: Stored Data Manipulation", "Impact", "TA0040"],
  "T1021.004": ["Remote Services: SSH", "Lateral Movement", "TA0008"]
};
function mockMitreRef(id, evidence) {
  const [name, tactic, tacticId] = MOCK_MITRE_CATALOG[id];
  const ref = { id, name, tactic, tactic_id: tacticId, url: "https://attack.mitre.org/techniques/" + id.replace(".", "/") + "/" };
  if (evidence) ref.evidence = evidence;
  return ref;
}

const MOCK_DB = {
  health: {
    agent_status: "ONLINE",
    protection_status: "VERIFIED",
    checked_at: new Date().toISOString()
  },
  incidents: [
    {
      incident_id: 1,
      agent_id: "AGENT-001",
      risk_score: 85,
      severity: "high",
      status: "open",
      first_seen: "2026-12-05T12:30:00Z",
      last_seen: "2026-12-05T12:30:10Z",
      event_count: 4,
      source_ips: ["192.168.1.50"], // MOCK
      summary: "Possible unauthorized document access",
      recommendation: {
        action: "ISOLATE_HOST",
        label: "Izolare stație",
        priority: "high",
        reasons: [
          "Scor de risc 85/100 (70 sau mai mult: ridicat).",
          "Fișierele au fost modificate, șterse sau mutate (FILE_MODIFIED), nu doar deschise.",
          "Procese asociate cu transfer sau automatizare: python3.",
          "Utilizatori identificați (auditd): devuser."
        ],
        steps: [
          "După confirmarea unui om, deconectează stația de la rețea (nu o opri, ca să păstrezi dovezile).",
          "Exportă raportul incidentului și verifică procesele și conexiunile active pe stație."
        ],
        requires_human_decision: true,
        note: "Recomandare automată bazată pe reguli. Sistemul nu execută nicio acțiune: decizia aparține unui om."
      },
      risk_factors: [
        { code: "EVENT_CORRELATION", description: "Incident nou: FILE_READ pe HS-001 (citire/modificare/ștergere): scor de pornire 70", points: 70, details: [] },
        { code: "SOAR_ANALYSIS", description: "Analiză SOAR (nivel high, scor SOAR 85): +15 față de scorul anterior", points: 15, details: ["+35p: Citire document-capcană (posibilă recunoaștere)", "+25p: Proces asociat cu automatizare sau exfiltrare ('python3')", "+15p: Accesare în afara orelor de program (ora 22:10)"] }
      ],
      mitre: {
        indicative: true,
        note: "Mapare orientativă MITRE ATT&CK (MOCK): arată cu ce tehnici seamănă comportamentul observat, nu dovedește un atac.",
        techniques: [
          mockMitreRef("T1059.006", ["proces 'python3'"]),
          mockMitreRef("T1083", ["FILE_READ pe HS-001"]),
          mockMitreRef("T1021.004", ["sesiune SSH de la 192.168.1.50 (auditd)"]),
          mockMitreRef("T1005", ["FILE_READ pe HS-001"]),
          mockMitreRef("T1565.001", ["FILE_MODIFIED pe HS-002"])
        ],
        attack_chain: [
          { tactic: "Execution", tactic_id: "TA0002", url: "https://attack.mitre.org/tactics/TA0002/", technique_ids: ["T1059.006"] },
          { tactic: "Discovery", tactic_id: "TA0007", url: "https://attack.mitre.org/tactics/TA0007/", technique_ids: ["T1083"] },
          { tactic: "Lateral Movement", tactic_id: "TA0008", url: "https://attack.mitre.org/tactics/TA0008/", technique_ids: ["T1021.004"] },
          { tactic: "Collection", tactic_id: "TA0009", url: "https://attack.mitre.org/tactics/TA0009/", technique_ids: ["T1005"] },
          { tactic: "Impact", tactic_id: "TA0040", url: "https://attack.mitre.org/tactics/TA0040/", technique_ids: ["T1565.001"] }
        ],
        chain_summary: "Execution → Discovery → Lateral Movement → Collection → Impact",
        factors: [
          { index: 0, code: "EVENT_CORRELATION", techniques: [mockMitreRef("T1083"), mockMitreRef("T1005")], details: [] },
          { index: 1, code: "SOAR_ANALYSIS", techniques: [mockMitreRef("T1083"), mockMitreRef("T1005"), mockMitreRef("T1059.006")],
            details: [[mockMitreRef("T1083"), mockMitreRef("T1005")], [mockMitreRef("T1059.006")], []] }
        ]
      },
      events: [
        {
          event_id: "evt-001",
          document_id: "HS-001",
          agent_id: "AGENT-001",
          event_type: "FILE_READ",
          source: "inotify",
          timestamp: "2026-12-05T12:30:00Z",
          process_name: "python3",
          username: "devuser",
          is_test: false,
          test_id: null
        },
        {
          event_id: "evt-002",
          document_id: "HS-002",
          agent_id: "AGENT-001",
          event_type: "FILE_MODIFIED",
          source: "inotify+auditd",
          timestamp: "2026-12-05T12:30:10Z",
          process_name: "vim",
          username: "devuser",
          is_test: false,
          test_id: null,
          source_ip: "192.168.1.50" // MOCK: sesiune SSH
        }
      ]
    }
  ],
  events: [
    {
      event_id: "evt-002",
      document_id: "HS-002",
      agent_id: "AGENT-001",
      event_type: "FILE_MODIFIED",
      source: "inotify+auditd",
      timestamp: "2026-12-05T12:30:10Z",
      process_name: "vim",
      username: "devuser",
      is_test: false,
      test_id: null,
      source_ip: "192.168.1.50", // MOCK: sesiune SSH
      incident_id: 1
    },
    {
      event_id: "evt-001",
      document_id: "HS-001",
      agent_id: "AGENT-001",
      event_type: "FILE_READ",
      source: "inotify",
      timestamp: "2026-12-05T12:30:00Z",
      process_name: "python3",
      username: "devuser",
      is_test: false,
      test_id: null,
      incident_id: 1
    },
    {
      event_id: "evt-test-001",
      document_id: "HS-TEST",
      agent_id: "AGENT-001",
      event_type: "FILE_READ",
      source: "inotify",
      timestamp: "2026-12-05T12:25:00Z",
      process_name: "honeyhealth",
      username: "agent",
      is_test: true,
      test_id: "test-uuid-1"
    }
  ],
  tests: {}
};

async function mockApi(path, options = {}) {
  const method = (options.method || "GET").toUpperCase();
  const cleanPath = path.split("?")[0];

  if (cleanPath === "/api/ping" && method === "GET") {
    return { status: "ok" };
  }

  if (cleanPath === "/api/health" && method === "GET") {
    return { ...MOCK_DB.health, checked_at: new Date().toISOString() };
  }

  // MOCK (marcat): forma raspunsului GET /api/health/coverage din API_CONTRACT sectiunea 17
  if (cleanPath === "/api/health/coverage" && method === "GET") {
    const t = new Date(Date.now() - 42000).toISOString();
    const mk = (id, label, event_type) => ({ id, label, event_type, required: true, status: "proven", proven_at: t, age_seconds: 42, detail: "MOCK" });
    return {
      agent_id: "AGENT-001", status: "VERIFIED", coverage_percent: 100, proof_ttl_seconds: 86400,
      last_test_at: t, last_proof_at: t,
      checks: [
        mk("heartbeat", "Agent online, monitor pornit (heartbeat)", null),
        mk("detect_opened", "Detectare deschidere fișier", "FILE_OPENED"),
        mk("detect_modified", "Detectare modificare fișier", "FILE_MODIFIED"),
        mk("detect_moved", "Detectare mutare/redenumire fișier", "FILE_MOVED"),
        mk("detect_deleted", "Detectare ștergere fișier", "FILE_DELETED"),
        mk("integrity", "Integritate SHA-256 a documentelor-capcană", null),
        { id: "attribution", label: "Atribuire utilizator/IP (auditd)", event_type: null, required: false,
          status: "unproven", proven_at: null, age_seconds: null, detail: "MOCK" },
      ],
      missing: [],
      documents: { total: 0, verified_now: 0, verified_in_ttl: 0, items: [] },
      test_history: [{ test_id: "mock-test-0001", status: "passed", created_at: t, completed_at: t, is_test: true,
        proven_event_types: ["FILE_OPENED", "FILE_MODIFIED", "FILE_MOVED", "FILE_DELETED"], missing_event_types: [] }],
      limitations: ["MOCK: date fictive, fără backend."],
    };
  }

  // MOCK (marcat): forma raspunsurilor /api/honeyai/* din API_CONTRACT sectiunea 20
  if (cleanPath === "/api/honeyai/status" && method === "GET") {
    return { llm: { mode: "auto", ollama: { available: true, model: "llama3.2:3b", detail: "MOCK" }, anthropic_configured: false,
      effective: "ollama:llama3.2:3b" }, running: false, running_trigger: null,
      profile: { company: "Clinica Demo (MOCK)", domain: "clinica-demo.example", departments: ["HR", "Financiar", "IT"], sector: "clinică" },
      active_traps: 2, max_traps: 8, replace_fraction: 0.3, key_required: false };
  }
  if (cleanPath === "/api/honeyai/trends" && method === "GET") {
    return { source: "local:trends.json (MOCK)", reviewed: "2026-12-05", note: "MOCK", references: [],
      trends: [
        { id: "cloud-keys", label: "Chei de acces cloud", description: "MOCK", sources: ["Verizon DBIR", "ENISA Threat Landscape"], weight: 3, active_documents: 1, touches: 2 },
        { id: "payroll-hr", label: "Date salariale și HR", description: "MOCK", sources: ["Verizon DBIR"], weight: 2, active_documents: 1, touches: 0 },
      ] };
  }
  if (cleanPath === "/api/honeyai/runs" && method === "GET") {
    return [{ run_id: "mock-run-1", trigger: "cron", started_at: new Date().toISOString(), finished_at: new Date().toISOString(),
      status: "ok", generator: "ollama:llama3.2:3b", llm_detail: "MOCK", trends_source: "local:trends.json", trends: ["cloud-keys"],
      items: [{ action: "created", document_id: "HS-900", filename: "aws_credentials_backup_IT_2025.txt", trend_id: "cloud-keys",
        trend_label: "Chei de acces cloud", trend_source: "MOCK", generator: "ollama:llama3.2:3b", verification: "passed", detail: "MOCK" }] }];
  }
  if (cleanPath === "/api/honeyai/regenerate" && method === "POST") {
    return { status: "started", trigger: "manual" };
  }
  if (cleanPath === "/api/documents" && method === "GET") {
    return [{ document_id: "HS-900", filename: "aws_credentials_backup_IT_2025.txt", department: "IT", origin: "honeyai",
      trend_id: "cloud-keys", trend_label: "Chei de acces cloud", trend_source: "MOCK", generator: "ollama:llama3.2:3b" }];
  }

  if (cleanPath === "/api/notifications/test" && method === "POST") {
    return { status: "not_configured", is_test: true }; // MOCK
  }

  if (cleanPath === "/api/stats" && method === "GET") {
    const open = MOCK_DB.incidents.filter((i) => i.status === "open").length;
    return { total_documents: 0, total_events: MOCK_DB.events.filter((e) => !e.is_test).length,
      open_incidents: open, resolved_incidents: MOCK_DB.incidents.length - open, online_agents: 1, total_agents: 1 };
  }

  if (cleanPath === "/api/agents" && method === "GET") {
    return [{ agent_id: "AGENT-001", hostname: "mock-host", monitor_running: true, tracked_files: 0,
      last_heartbeat: new Date().toISOString(), status: "ONLINE" }];
  }

  if (cleanPath === "/api/health/test" && method === "POST") {
    const body = options.body ? JSON.parse(options.body) : {};
    const testId = "test-" + Math.floor(1000 + Math.random() * 9000);
    const agentId = body.agent_id || "AGENT-001";
    MOCK_DB.tests[testId] = { test_id: testId, agent_id: agentId, status: "pending" };
    MOCK_DB.events.unshift({
      event_id: "evt-" + testId,
      document_id: "HS-TEST",
      agent_id: agentId,
      event_type: "FILE_OPENED",
      source: "inotify",
      timestamp: new Date().toISOString(),
      process_name: "honeyhealth-selftest",
      username: "agent",
      is_test: true,
      test_id: testId
    });
    return { test_id: testId, status: "pending" };
  }

  if (cleanPath === "/api/incidents" && method === "GET") {
    return MOCK_DB.incidents.map(({ events, ...inc }) => inc);
  }

  const detailMatch = cleanPath.match(/^\/api\/incidents\/([^/]+)$/);
  if (detailMatch && method === "GET") {
    const id = detailMatch[1];
    const inc = MOCK_DB.incidents.find((x) => String(x.incident_id) === String(id));
    if (!inc) throw new Error("HTTP 404");
    return { ...inc };
  }

  const resolveMatch = cleanPath.match(/^\/api\/incidents\/([^/]+)\/resolve$/);
  if (resolveMatch && method === "POST") {
    const id = resolveMatch[1];
    const inc = MOCK_DB.incidents.find((x) => String(x.incident_id) === String(id));
    if (!inc) throw new Error("HTTP 404");
    inc.status = "resolved";
    return { ...inc };
  }

  if (cleanPath === "/api/events" && method === "GET") {
    return [...MOCK_DB.events];
  }

  // MOCK pentru GET /api/users/{username}/history (același format ca în API_CONTRACT secțiunea 15)
  const historyMatch = cleanPath.match(/^\/api\/users\/([^/]+)\/history$/);
  if (historyMatch && method === "GET") {
    const username = decodeURIComponent(historyMatch[1]);
    const events = MOCK_DB.events
      .filter((e) => e.username === username && !e.is_test)
      .sort((a, b) => b.timestamp.localeCompare(a.timestamp));
    if (events.length === 0) {
      const err = new Error("HTTP 404");
      err.httpStatus = 404;
      throw err;
    }
    const points = { FILE_OPENED: 10, FILE_READ: 15, FILE_MODIFIED: 25, FILE_MOVED: 25, FILE_DELETED: 35 };
    const breakdown = [];
    Object.keys(points).forEach((type) => {
      const n = events.filter((e) => e.event_type === type).length;
      if (n) breakdown.push({ code: type, description: `Acțiune ${type} ×${n}`, points: points[type] });
    });
    const docs = [...new Set(events.map((e) => e.document_id))].sort();
    if (events.length > 1) breakdown.push({ code: "REPEATED_ACTIVITY", description: `Activitate repetată: ${events.length} evenimente în total`, points: Math.min(20, (events.length - 1) * 2) });
    if (docs.length > 1) breakdown.push({ code: "MULTIPLE_DOCUMENTS", description: `Documente-capcană diferite atinse: ${docs.length}`, points: Math.min(20, (docs.length - 1) * 10) });
    const incidentIds = [...new Set(events.map((e) => e.incident_id).filter(Boolean))];
    const incidents = MOCK_DB.incidents.filter((i) => incidentIds.includes(i.incident_id)).map(({ events: _e, ...inc }) => inc);
    const open = incidents.filter((i) => i.status === "open").length;
    if (open) breakdown.push({ code: "OPEN_INCIDENTS", description: `Incidente deschise asociate: ${open}`, points: Math.min(20, open * 10) });
    const score = Math.min(100, breakdown.reduce((sum, b) => sum + b.points, 0));
    const times = events.map((e) => e.timestamp).sort();
    return {
      username,
      event_count: events.length,
      incident_count: incidents.length,
      first_seen: times[0],
      last_seen: times[times.length - 1],
      documents: docs,
      processes: [...new Set(events.map((e) => e.process_name).filter(Boolean))].sort(),
      source_ips: [...new Set(events.map((e) => e.source_ip).filter(Boolean))].sort(),
      cumulative_score: score,
      severity: score >= 70 ? "high" : score >= 40 ? "medium" : "low",
      score_breakdown: breakdown,
      incidents,
      events,
    };
  }

  throw new Error(`Endpoint mock nedefinit: ${method} ${path}`);
}