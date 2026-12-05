# HoneyShare - API Contract v1.0

## 1. Project

HoneyShare - Verified Cyber Deception

Modules:
- Honeyfile Generator
- HoneyFusion
- HoneyHealth
- HoneyIntelligence
- HoneyTimeline

## 2. Team responsibilities

M1 - Cybersecurity Agent
M2 - Backend and Database
M3 - Frontend and Product

## 3. Base URL

http://127.0.0.1:5000

Communication protocol: HTTP
Data format: JSON
Content-Type: application/json
Timestamp format: ISO 8601 UTC

## 4. API Endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| GET | /api/ping | Check backend connection |
| POST | /api/documents | Generate honeyfile |
| GET | /api/documents | List honeyfiles |
| POST | /api/events | Submit security event |
| GET | /api/events | List security events |
| POST | /api/agents/heartbeat | Agent heartbeat |
| GET | /api/agents | List agents |
| POST | /api/health/report | Submit health report |
| GET | /api/health | Protection status |
| POST | /api/health/test | Start protection test |
| GET | /api/health/test/pending | Retrieve pending tests |
| GET | /api/incidents | List incidents |
| GET | /api/incidents/{id} | Incident details |
| POST | /api/incidents/{id}/resolve | Resolve incident |
| GET | /api/stats | Dashboard statistics |

## 5. Document object

{
    "document_id": "HS-001",
    "filename": "Employee_Salaries.csv",
    "department": "HR",
    "path": "data/honeyfiles/Employee_Salaries.csv",
    "sha256": "file_hash",
    "agent_id": "AGENT-001",
    "created_at": "2026-12-05T12:00:00Z"
}

## 6. Document creation request

POST /api/documents

{
    "name": "Employee_Salaries",
    "department": "HR",
    "file_type": "csv"
}

The backend calls the generator module.
The server generates the document ID and safe file path.
The response contains the created document object.

## 7. Security event object

POST /api/events

{
    "event_id": "unique-uuid",
    "document_id": "HS-001",
    "agent_id": "AGENT-001",
    "event_type": "FILE_READ",
    "source": "inotify",
    "timestamp": "2026-12-05T12:30:00Z",
    "process_name": null,
    "username": null,
    "is_test": false,
    "test_id": null
}

Allowed event types:
- FILE_OPENED
- FILE_READ
- FILE_MODIFIED
- FILE_DELETED
- FILE_MOVED

Unknown information must remain null.

Repeated event IDs must not create duplicate events.

## 8. Agent heartbeat

POST /api/agents/heartbeat

{
    "agent_id": "AGENT-001",
    "hostname": "HoneyShare-Linux",
    "monitor_running": true,
    "tracked_files": 5,
    "timestamp": "2026-12-05T12:30:00Z"
}

Heartbeat interval: 5 seconds
Agent offline timeout: 20 seconds

## 9. HoneyHealth report

POST /api/health/report

{
    "agent_id": "AGENT-001",
    "document_id": "HS-001",
    "file_exists": true,
    "integrity_ok": true,
    "timestamp": "2026-12-05T12:30:00Z"
}

Document availability:
- PRESENT
- MISSING
- UNKNOWN

Integrity status:
- PASSED
- FAILED
- UNVERIFIED

Agent status:
- ONLINE
- OFFLINE

Protection status:
- VERIFIED
- DEGRADED
- UNVERIFIED

An online agent does not automatically mean
that protection is verified.

## 10. HoneyHealth self-test

POST /api/health/test

{
    "agent_id": "AGENT-001"
}

Response:

{
    "test_id": "unique-test-uuid",
    "status": "pending"
}

The agent retrieves pending tests using:

GET /api/health/test/pending?agent_id=AGENT-001

The agent reads a dedicated test file.

The real file monitor detects the operation.

The resulting security event contains:

{
    "is_test": true,
    "test_id": "unique-test-uuid"
}

The backend confirms the test only after receiving
and storing the expected monitoring event.

Test status:
- pending
- passed
- failed

Test timeout: 30 seconds.

Test events must not create security incidents.

## 11. Incident object

{
    "incident_id": 1,
    "agent_id": "AGENT-001",
    "risk_score": 70,
    "severity": "high",
    "status": "open",
    "first_seen": "2026-12-05T12:30:00Z",
    "last_seen": "2026-12-05T12:30:10Z",
    "event_count": 4,
    "summary": "Possible unauthorized document access"
}

Severity levels:
- low
- medium
- high

Incident status:
- open
- resolved

## 12. API response conventions

Successful read:
HTTP 200

Successful creation:
HTTP 201

Invalid request:
HTTP 400

Unauthorized request:
HTTP 401

Resource not found:
HTTP 404

Internal server error:
HTTP 500

Error response:

{
    "status": "error",
    "message": "Description of the error"
}

GET collection endpoints return JSON arrays.
GET incident details returns an incident object
and its associated events.

## 13. Frontend refresh

Polling interval: 2 seconds.

If the backend becomes unavailable,
the frontend must display a connection error.

## 14. Development rules

- Each member works on their own branch.
- Do not change API fields without team agreement.
- Do not commit secrets or generated databases.
- Do not commit Python virtual environments.
- Use synthetic documents only.
- Test only on authorized systems.
- AI analysis is optional.
- Do not invent missing security evidence.
- A heartbeat alone does not verify detection.
## 15. Authentication of agent endpoints (X-API-Key)

Added after v1.0. It is an **additive** change: request and response bodies are unchanged.

Endpoints used by the agent require the HTTP header `X-API-Key: <AGENT_API_KEY>`:

| Method | Endpoint |
| --- | --- |
| POST | /api/events |
| POST | /api/agents/heartbeat |
| POST | /api/health/report |
| GET | /api/health/test/pending |
| GET | /api/agents/{agent_id}/commands |

All other endpoints (dashboard reads, `/api/health/test`, incident resolve, `/api/ping`, `/track/{id}`)
stay open for now; dashboard login is a separate step.

Missing or wrong key:

HTTP 401

{
    "status": "error",
    "message": "Missing or invalid API key"
}

Server without `AGENT_API_KEY` configured: HTTP 500
(`"Server misconfigured: AGENT_API_KEY is not set"`) on the endpoints above.

Every rejected request is recorded as an open incident from `BACKEND-GUARD`
("Unauthorized API access from <ip>: ..."), one incident per source IP that grows
`event_count`/`risk_score` instead of creating a new row each time.
The key value that was sent is never stored. Setup: see `docs/API_KEY.md`.
