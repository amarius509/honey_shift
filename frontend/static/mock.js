const USE_MOCK = false;
const API_BASE_URL = "http://10.151.40.141:5000";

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
      risk_score: 70,
      severity: "high",
      status: "open",
      first_seen: "2026-12-05T12:30:00Z",
      last_seen: "2026-12-05T12:30:10Z",
      event_count: 4,
      summary: "Possible unauthorized document access",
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
        }
      ]
    }
  ],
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

  throw new Error(`Endpoint mock nedefinit: ${method} ${path}`);
}