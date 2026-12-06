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
| GET | /api/users/{username}/history | User history: events, incidents, cumulative score |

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

## 15. User history (extension, backward compatible)

GET /api/users/{username}/history?limit=100

Shows who touched the honeyfiles and what else that user did. `username` matches the `username`
field of stored events (filled by the agent through auditd on Linux; for canary beacons it is the
client IP). Test events (`is_test: true`) are excluded. `limit` caps the `events` array
(default 100, min 1, max 500, newest first, like GET /api/events).

Response (HTTP 200):

{
    "username": "kali",
    "event_count": 2,
    "incident_count": 1,
    "first_seen": "2026-12-06T10:00:00Z",
    "last_seen": "2026-12-06T10:00:05Z",
    "documents": ["HS-001", "HS-002"],
    "processes": ["cat", "python3"],
    "cumulative_score": 57,
    "severity": "medium",
    "score_breakdown": [
        {"code": "FILE_OPENED", "description": "...", "points": 10},
        {"code": "FILE_MODIFIED", "description": "...", "points": 25}
    ],
    "incidents": [ { "incident_id": 1, "risk_score": 70, "status": "open", "...": "incident object" } ],
    "events": [ { "event_id": "...", "event_type": "FILE_MODIFIED", "...": "event object" } ]
}

Unknown user (no non-test events with that username): HTTP 404 with the standard error object.

`cumulative_score` (0-100) is deterministic and explainable: the sum of `score_breakdown[].points`, capped at 100.
- +10 / +15 / +25 / +25 / +35 once for each event type seen: FILE_OPENED / FILE_READ / FILE_MODIFIED / FILE_MOVED / FILE_DELETED
- +2 for every event after the first (max +20) - code REPEATED_ACTIVITY
- +10 for every different document after the first (max +20) - code MULTIPLE_DOCUMENTS
- +10 for every open incident linked to the user (max +20) - code OPEN_INCIDENTS

`severity`: high when score >= 70, medium when >= 40, otherwise low (same thresholds as incidents).
This score is about a user across incidents; it does not replace `risk_score` of an incident.

Agent note (HoneyFusion): when auditd is available, events carry `process_name`, `username` and
`source: "inotify+auditd"`. Without auditd these stay null and `source` stays "inotify".
