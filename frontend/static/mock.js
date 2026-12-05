// Flag pentru lucrul offline fără backend
const USE_MOCK = true;

const MOCK_DB = {
  health: { status: "ok", mode: "mock", checked_at: new Date().toISOString() },
  incidents: [
    {
      id: "INC-101",
      title: "Acces neautorizat pe honeyfile salaries_2026.xlsx",
      severity: "high",
      source_type: "real", // "real" sau "test"
      status: "open",
      timestamp: "2026-12-05T11:30:00Z",
      src_ip: "10.0.14.23",
      host: "WORKSTATION-FIN-04",
      details: "Proces necunoscut a deschis fișierul momeală din folderul partajat Finance."
    },
    {
      id: "INC-102",
      title: "Verificare periodică senzor de recepție",
      severity: "low",
      source_type: "test",
      status: "resolved",
      timestamp: "2026-12-05T11:15:00Z",
      src_ip: "127.0.0.1",
      host: "HONEYSHARE-SENSOR-01",
      details: "Eveniment generat automat prin Health Test."
    }
  ]
};

async function mockApi(path, options = {}) {
  const method = (options.method || "GET").toUpperCase();

  if (path === "/api/health" && method === "GET") {
    return { ...MOCK_DB.health, checked_at: new Date().toISOString() };
  }

  if (path === "/api/health/test" && method === "POST") {
    const testIncident = {
      id: "INC-" + Math.floor(200 + Math.random() * 800),
      title: "Health Test Triggered",
      severity: "low",
      source_type: "test",
      status: "open",
      timestamp: new Date().toISOString(),
      src_ip: "127.0.0.1",
      host: "LOCAL-DEMO",
      details: "Incident de test generat din butonul Run Health Test."
    };
    MOCK_DB.incidents.unshift(testIncident);
    return { ok: true, incident: testIncident };
  }

  if (path === "/api/incidents" && method === "GET") {
    return [...MOCK_DB.incidents];
  }

  const resolveMatch = path.match(/^\/api\/incidents\/([^/]+)\/resolve$/);
  if (resolveMatch && method === "POST") {
    const id = resolveMatch[1];
    const item = MOCK_DB.incidents.find((x) => x.id === id);
    if (!item) throw new Error("Incident inexistent");
    item.status = "resolved";
    return { ...item };
  }

  throw new Error(`Endpoint mock nedefinit: ${method} ${path}`);
}