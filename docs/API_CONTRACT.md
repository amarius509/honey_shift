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
| GET | /api/notifications/status | Is Telegram alerting configured? (section 19) |
| POST | /api/notifications/test | Send a clearly marked TEST alert to Telegram (section 19) |
| GET | /api/health/coverage | Coverage proof: detection demonstrated by HoneyHealth (section 17) |
| POST | /api/health/test | Start protection test |
| GET | /api/health/test/pending | Retrieve pending tests |
| GET | /api/incidents | List incidents |
| GET | /api/incidents/{id} | Incident details |
| GET | /api/incidents/{id}/report | Exportable incident report (Markdown or PDF) |
| POST | /api/incidents/{id}/resolve | Resolve incident |
| GET | /api/stats | Dashboard statistics |
| GET | /api/users/{username}/history | User history: events, incidents, cumulative score |
| GET | /api/honeyai/status | HoneyAI: local AI state, profile, running flag (section 20) |
| GET | /api/honeyai/trends | HoneyAI: current trends with their sources (section 20) |
| GET | /api/honeyai/runs | HoneyAI: audit log of runs (section 20) |
| POST | /api/honeyai/regenerate | HoneyAI: "Regenerate now" button (section 20) |
| GET | /api/honeyai/touch-stats | HoneyAI: real touches per trap/trend, no alerts (section 20) |
| GET | /api/honeyai/verify | HoneyAI: HoneyHealth check of new traps (section 20) |
| POST | /api/honeyai/runs | HoneyAI: write an audit record (section 20, HoneyAI key) |
| POST | /api/honeyai/retire | HoneyAI: retire an unused HoneyAI trap (section 20, HoneyAI key) |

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

## 11.1 Risk score explanation (extension, backward compatible)

Every incident object returned by GET /api/incidents, GET /api/incidents/{id} and
POST /api/incidents/{id}/resolve has an extra field `risk_factors`: an ordered list that explains
`risk_score`. The sum of `points` is always equal to `risk_score`.

{
    "incident_id": 1,
    "risk_score": 90,
    "risk_factors": [
        {
            "code": "EVENT_CORRELATION",
            "description": "Incident nou: FILE_OPENED pe HS-001 (alt tip de acțiune): scor de pornire 50",
            "points": 50,
            "details": []
        },
        {
            "code": "SOAR_ANALYSIS",
            "description": "Analiză SOAR (nivel high, scor SOAR 75): +25 față de scorul anterior",
            "points": 25,
            "details": ["+25p: Proces asociat cu automatizare sau exfiltrare ('curl')", "+15p: ..."]
        },
        {
            "code": "EVENT_CORRELATION",
            "description": "Încă un eveniment real în același incident (FILE_MODIFIED pe HS-001): +15",
            "points": 15,
            "details": []
        }
    ]
}

Fields of a factor:
- `code`: EVENT_CORRELATION (incident creation / one more correlated event), SOAR_ANALYSIS
  (change caused by the SOAR engine) or UNEXPLAINED (incident created without details, e.g. before
  this feature or by the anti-flood guard; one entry holding the whole score).
- `description`: text for people (Romanian).
- `points`: integer; can be negative when SOAR re-evaluates and lowers the score.
- `details`: the individual SOAR factors that were computed for that evaluation (empty for other codes).

Existing fields are unchanged. Clients that ignore `risk_factors` keep working.

## 11.2 Exportable incident report (extension, backward compatible)

GET /api/incidents/{id}/report?format=md
GET /api/incidents/{id}/report?format=pdf

`format` is `md` (default, `text/markdown; charset=utf-8`) or `pdf` (`application/pdf`).
The response is a file download: `Content-Disposition: attachment; filename="honeyshare-incident-{id}.md|pdf"`.
It is not JSON.

The report contains only what the backend knows: summary (status, severity, risk score, first/last seen),
the score explanation (`risk_factors`, section 11.1), the honeyfiles involved (filename, path, SHA-256 at
creation), a chronological event timeline (user, process, source), how the events were detected and their
limits, and a section left "to be completed" by a human analyst (impact, measures taken, probable cause).
HoneyHealth test events are not included. Unknown values are shown as "-". The report is a starting
point for documentation (for example NIS2 reporting), not an official notification.
Text coming from events is escaped (Markdown and PDF).

Errors (standard error object): 404 if the incident does not exist, 400 if `format` is not `md` or `pdf`.

## 11.3 Response recommendation (extension, backward compatible)

GET /api/incidents/{id} (details only, not the list) has an extra field `recommendation`:

{
    "recommendation": {
        "action": "ISOLATE_HOST",
        "label": "Izolare stație",
        "priority": "high",
        "reasons": [
            "Scor de risc 90/100 (peste 70: ridicat).",
            "Procese asociate cu transfer sau automatizare: curl.",
            "Utilizatori identificați (auditd): kali."
        ],
        "steps": ["După confirmarea unui om, deconectează stația de la rețea ..."],
        "requires_human_decision": true,
        "note": "Recomandare automată bazată pe reguli. Sistemul nu execută nicio acțiune: decizia aparține unui om."
    }
}

The system only recommends; it never isolates a host or blocks an account by itself.
- `action`: `NONE` (incident resolved), `MONITOR`, `ISOLATE_HOST`, `BLOCK_ACCOUNT`.
- `priority`: `low` (score < 40), `medium` (40-69), `high` (>= 70).
- `reasons`: why, in plain language (score, modified/deleted files, transfer tools, identified users, recurrence).
- `steps`: suggested next steps for a human. `requires_human_decision` is always true.

Rules (deterministic, evaluated in this order):
1. incident `resolved` -> NONE.
2. score >= 70 and (files modified/deleted/moved or a transfer tool such as curl/wget/scp/tar/python) -> ISOLATE_HOST.
3. a known account other than root and (score >= 70, or score >= 40 and the user appears in other incidents) -> BLOCK_ACCOUNT.
4. score >= 70 otherwise (unknown/external user or only root) -> ISOLATE_HOST.
5. otherwise -> MONITOR.
Usernames that are IP addresses (canary beacon) are external sources, not accounts. `root` is never recommended for blocking.
The exported report (section 11.2) includes the same recommendation.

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

## 16. Source IP (extension, backward compatible)

Optional, additive field `source_ip` (string or `null`): the IP address the access came from.
No existing field changes meaning and no field is removed; clients that ignore it keep working,
and an agent that does not send it is still accepted (stored as `null`).

Where it appears:
- `POST /api/events` request (optional) and every event object returned by `GET /api/events`,
  `GET /api/incidents/{id}` (`events[]`) and `GET /api/users/{username}/history` (`events[]`).
- `source_ips` (array of strings, possibly empty, sorted) on every incident object returned by
  `GET /api/incidents` and `GET /api/incidents/{id}`: distinct IPs of its real (non-test) events,
  plus the blocked IP for incidents opened by the anti-flood guard (`agent_id: "BACKEND-GUARD"`).
- `source_ips` (array) in `GET /api/users/{username}/history`.
- The exported incident report (`/api/incidents/{id}/report`, md and pdf) has an "IP sursa" row and column.

Who fills it:
1. Agent (HoneyFusion) - when the access comes from a remote session (SSH). auditd records the client
   address when sshd opens the session (`USER_LOGIN` / `USER_START`, fields `ses` and `addr`); the same `ses`
   appears in the audit record of the touched file, so the agent maps session -> IP. It is NOT guessed
   from processes. Local access, access without auditd, or an unknown session -> `null`.
2. Backend - canary beacon `GET /track/{document_id}`: the IP of the client that requested the pixel
   (`source: "canary_beacon"`). For beacons `username` still contains the same IP (existing convention).
3. Backend - anti-flood guard: the blocked IP is stored on the `BACKEND-GUARD` incident.

Validation: the backend accepts only valid IPv4/IPv6 addresses. Anything else (host names, free text,
empty string) is stored as `null` and the event is still accepted (HTTP 201), so an agent never loses
an event because of this field. The value is shown as text only (escaped in the dashboard and reports).

`null` means "not known": for events whose `source` includes `auditd` the dashboard shows "local" (a
session without a remote address), otherwise "necunoscut" (no auditd). `source_ip` of the agent's own
HTTP request is never used for blocking: SOAR still receives `source_ip = "unknown"` for agent events.

Example event (SSH session from 192.168.1.50):

{
    "event_id": "unique-uuid",
    "document_id": "HS-001",
    "agent_id": "AGENT-001",
    "event_type": "FILE_OPENED",
    "source": "inotify+auditd",
    "timestamp": "2026-12-06T10:00:00Z",
    "process_name": "cat",
    "username": "kali",
    "is_test": false,
    "test_id": null,
    "source_ip": "192.168.1.50"
}

## 17. Coverage proof - "Detecție dovedită" (extension, backward compatible)

New, read-only, additive endpoint. No existing endpoint, field or status changes meaning
(`GET /api/health` and `protection_status` are untouched).

GET /api/health/coverage            (optional query: `?agent_id=AGENT-001`; default = the agent with the newest heartbeat)

Answers: "which parts of the detection chain has HoneyHealth *demonstrated* recently?". It only reads the database:
it never creates events, incidents or tests. Self-test events keep `is_test: true` + `test_id` and never create incidents (section 10).

Response:

{
    "agent_id": "AGENT-001",
    "status": "VERIFIED",                 // VERIFIED | DEGRADED | UNVERIFIED
    "coverage_percent": 100,              // 0-100, see "Score"
    "proof_ttl_seconds": 86400,           // how long a detection proof stays valid (env HONEYSHARE_PROOF_TTL_SECONDS)
    "last_test_at": "2026-12-06T10:00:00Z",   // creation time of the newest self-test, or null
    "last_proof_at": "2026-12-06T10:00:03Z",  // newest detection proof, or null
    "checks": [
        {
            "id": "detect_opened",        // heartbeat | detect_opened | detect_modified | detect_moved | detect_deleted | integrity | attribution
            "label": "Detectare deschidere fișier",
            "event_type": "FILE_OPENED",  // null for heartbeat / integrity / attribution
            "required": true,             // false = not part of coverage_percent
            "status": "proven",           // proven | partial | stale | failed | unproven | observed
            "proven_at": "2026-12-06T10:00:03Z",   // null if never proven
            "age_seconds": 42,
            "detail": "Demonstrat de self-testul 3f2a9c1e."
        }
    ],
    "missing": [ { "id": "detect_moved", "label": "...", "status": "failed", "reason": "..." } ],
    "documents": {
        "total": 3,
        "verified_now": 3,                // latest integrity report <= 60 s old, file present, hash matches
        "verified_in_ttl": 3,             // had a good integrity report within proof_ttl_seconds
        "items": [ { "document_id": "HS-001", "filename": "Employee_Salaries_HS-001.csv",
                     "status": "verified",       // verified | stale | failed | unverified
                     "verified_at": "2026-12-06T10:00:10Z", "verified_in_ttl": true } ]
    },
    "test_history": [                     // newest first, max 10
        { "test_id": "uuid", "status": "passed", "created_at": "...", "completed_at": "...", "is_test": true,
          "proven_event_types": ["FILE_OPENED", "FILE_MODIFIED", "FILE_MOVED", "FILE_DELETED"],
          "missing_event_types": [] }
    ],
    "limitations": [ "..." ]
}

How a check becomes `proven`:
- `heartbeat`: the agent's last heartbeat is <= 20 s old and `monitor_running` is true.
- `detect_*`: the newest self-test event of that `event_type` (`is_test = true`) whose `test_id` belongs to a
  self-test of the same agent that the backend confirmed (`status: passed`). A forged `is_test` event with an
  unknown `test_id`, and any real (non-test) event, are NOT proof.
- `integrity`: every document of the agent has a latest integrity report (`POST /api/health/report`) <= 60 s old
  with `file_exists` and `integrity_ok` true.
- `attribution` (user/IP through auditd): optional, not part of the percent. Only `observed` (a real event with
  `auditd` in `source` and a username within the TTL) or `unproven`; there is no dedicated self-test for it.

Other statuses: `stale` = proof older than `proof_ttl_seconds` (or integrity report older than 60 s);
`failed` = a finished self-test (older than 40 s) did not produce that event type, the agent is offline / monitor
stopped, or a document is missing / has a different hash; `partial` = integrity proven for only some documents;
`unproven` = no evidence yet.

Score: the 6 required checks weigh the same. `proven` = 1, `integrity` = fraction of verified documents, every other
status = 0. `coverage_percent = round(100 * sum / 6)`.
`status`: any `failed` or `stale` required check -> `DEGRADED`; else any `unproven` / `partial` -> `UNVERIFIED`;
else `VERIFIED`. This is separate from `protection_status` of `GET /api/health`.

Agent change (no new API fields): the self-test (section 10) now performs four real actions on dedicated fictional
files in the honeyfiles folder - read `_selftest.txt` (FILE_OPENED), rewrite it (FILE_MODIFIED), rename it and back
(FILE_MOVED), delete `_selftest_delete.txt` (FILE_DELETED). Each is detected by the real file monitor and sent with
`is_test: true` and the same `test_id`. The first event is still FILE_OPENED, so the test is confirmed within the 30 s timeout as before.
An agent that only sends FILE_OPENED keeps working: the other three checks become `failed` after its first finished test.

Limits (stated openly): the self-test proves the monitor on the honeyfiles folder using a dedicated test file, not each
document individually; inotify/watchdog does not see every read; integrity (SHA-256) detects content changes, not reads;
auditd adds user/IP but has its own limits (docs/AUDITD.md).

## 18. MITRE ATT&CK labels for the explainable score (extension, backward compatible)

`GET /api/incidents/{id}` (details only: not the list, not `resolve`) has an extra field `mitre`. It maps the observed
behaviour to MITRE ATT&CK techniques (https://attack.mitre.org). **The mapping is indicative**: simple deterministic
rules that say what the behaviour *resembles*; it does not prove that an attacker used the technique. `risk_factors`
(section 11.1) is NOT changed; the labels of each factor are in `mitre.factors`, aligned by position.

{
    "mitre": {
        "indicative": true,
        "note": "Mapare orientativă MITRE ATT&CK, ...",
        "techniques": [
            {
                "id": "T1560.001",
                "name": "Archive Collected Data: Archive via Utility",
                "tactic": "Collection",
                "tactic_id": "TA0009",
                "url": "https://attack.mitre.org/techniques/T1560/001/",
                "evidence": ["proces 'tar'"]
            }
        ],
        "attack_chain": [
            {"tactic": "Collection", "tactic_id": "TA0009", "url": "https://attack.mitre.org/tactics/TA0009/",
             "technique_ids": ["T1005", "T1560.001"]}
        ],
        "chain_summary": "Discovery → Collection → Exfiltration",
        "factors": [
            {"index": 0, "code": "EVENT_CORRELATION", "techniques": [ {technique without evidence} ], "details": []},
            {"index": 1, "code": "SOAR_ANALYSIS", "techniques": [ ... ], "details": [ [ {technique} ], [], ... ]}
        ]
    }
}

- `techniques`: all techniques of the incident (union of event-based rules and of the factors), ordered by tactic, then id.
  `evidence`: why (at most 5 entries, then "+N altele").
- `attack_chain`: the tactics reached, in ATT&CK matrix order (Initial Access, Execution, Defense Evasion, Credential Access,
  Discovery, Lateral Movement, Collection, Exfiltration, Impact). Only the main tactic of each technique is used.
- `factors[i]` belongs to `risk_factors[i]` (`index`, `code`); `factors[i].details[j]` belongs to `risk_factors[i].details[j]`
  (list of technique objects, empty when none). Technique objects here have no `evidence`.
- Empty incident: `techniques`, `attack_chain` and `factors` are empty lists and `chain_summary` is "".
- HoneyHealth test events (`is_test`) are never mapped.

Rules (backend/mitre_attack.py):

| Observation | Technique(s) |
| --- | --- |
| FILE_OPENED / FILE_READ | T1083 File and Directory Discovery, T1005 Data from Local System |
| FILE_MODIFIED | T1565.001 Stored Data Manipulation |
| 5 or more real FILE_MODIFIED in the incident | also T1486 Data Encrypted for Impact (resembles mass encryption) |
| FILE_DELETED | T1485 Data Destruction, T1070.004 File Deletion |
| FILE_MOVED | T1074.001 Local Data Staging |
| process tar, zip, gzip, bzip2, xz, 7z, rar | T1560.001 Archive via Utility |
| process scp, sftp, rsync, ftp | T1048 Exfiltration Over Alternative Protocol |
| process curl, wget, nc, ncat, netcat | T1041 Exfiltration Over C2 Channel |
| process python* / powershell, pwsh | T1059.006 / T1059.001 |
| event with `source_ip` and `auditd` in `source` (SSH session) | T1021.004 Remote Services: SSH |
| username root, admin, administrator, system | T1078 Valid Accounts |
| BACKEND-GUARD incident (API flood blocked) | T1110 Brute Force, T1499 Endpoint Denial of Service |

Processes are matched by whole word (`sync` does not match `nc`; `python3.11` matches `python`). Off-hours access,
weekend and watchlist recurrence raise the score but have no ATT&CK technique, so they carry no label.
The exported report (section 11.2) has a new section "2.1 Tehnici MITRE ATT&CK (orientativ)" (other sections keep their numbers).
Limits: the labels depend on the same event sources as the rest of the product (inotify does not see every read; user,
process and IP exist only with auditd), so a missing label does not mean the behaviour did not happen.

## 19. Telegram alerts (extension, backward compatible)

Optional and additive. Without configuration nothing changes: no request leaves the backend and every existing
endpoint behaves exactly as before. No existing field is changed.

Configuration (environment or the local `.env`, never committed; see `.env.example`):
`TELEGRAM_BOT_TOKEN` (from @BotFather) and `TELEGRAM_CHAT_ID`. The token is a secret: it is never logged and never returned by the API.

When an alert is sent (after the incident score is final, in a background task with a 3 s timeout):
- only for REAL events (`POST /api/events` with `is_test: false`, and the canary beacon `GET /track/{document_id}`);
  self-test events (`is_test: true`) and duplicate `event_id`s never alert;
- once for a new incident, and once more if its severity rises (low -> medium -> high). Further events of the
  same incident do not alert (alert-fatigue control). The state is in memory: after a backend restart an open incident may alert again;
- a Telegram failure (offline, bad token) is only logged: the event is still stored and `201` is still returned.

Message content (plain text, metadata only, never file content): incident id, severity and score, `document_id`,
`event_type`, `source`, `username`, `process_name`, `source_ip` and the dashboard URL (`HONEYSHARE_PUBLIC_URL`).

GET /api/notifications/status

{ "telegram_configured": true }

POST /api/notifications/test      (no body)

Sends a message that says it is a TEST and not a real incident. It creates no event and no incident.

{ "status": "sent", "is_test": true }     // sent | not_configured | failed | rate_limited (min 5 s between tests)

Limits (stated openly): delivery depends on Internet access to `api.telegram.org` and on Telegram; the dashboard stays
the source of truth. Whether the phone vibrates depends on the phone's notification settings.

## 20. HoneyAI - adaptive traps by trends (extension, backward compatible)

Optional and additive. Existing fields and behaviour do not change; the new fields are only present for traps created by HoneyAI
(`origin: "honeyai"`). Full guide (Romanian, with the Kali steps): `docs/HONEYAI.md`.

**Safety model.** The AI (local Ollama, or Claude API if `ANTHROPIC_API_KEY` is set, or Faker) writes only a *template* with
placeholders (`{NAME}`, `{PASSWORD}`, ...). The code fills the placeholders with synthetic values and a validator rejects real-looking
data and executable code, both in the template and in the final file. The backend validates again (defense in depth).

### 20.1 POST /api/documents - optional new fields

{
    "name": "hr-salarii-2025",
    "department": "HR",
    "file_type": "csv",                       // with "content": csv | txt | json
    "content": "id,name\n1,Ion Exemplu\n",    // OPTIONAL. If present, written as is (after validation) instead of the generator
    "modified_at": "2025-06-01T10:20:30Z",    // OPTIONAL. Modification time shown on disk (realism)
    "origin": "honeyai",                      // OPTIONAL. HoneyAI traps must send content
    "trend_id": "payroll-hr", "trend_label": "Date salariale si HR",
    "trend_source": "Verizon DBIR · local:trends.json", "generator": "ollama:llama3.2:3b"   // OPTIONAL labels
}

Response: the document object (section 5) plus, for HoneyAI traps only: `origin`, `trend_id`, `trend_label`, `trend_source`, `generator`.
Errors: `422` content rejected by the validator (message starts with "Conținut respins de validator"), `400` bad type / missing content, `401` HoneyAI trap without the HoneyAI key when `HONEYAI_API_KEY` is set.

GET /api/documents now also returns `origin` ("manual" | "honeyai") and `trend_id`, `trend_label`, `trend_source`, `generator`
(null for manual documents). Retired HoneyAI traps are not listed (nor counted in `/api/health`, `/api/stats`, `/api/health/coverage`).

### 20.2 HoneyAI key (header `X-HoneyAI-Key`)

A request that presents the key may ONLY call: `POST/GET /api/documents`, `GET /api/honeyai/{touch-stats,verify,trends,runs}`,
`POST /api/honeyai/{runs,retire}`, `GET /api/ping`. Anything else returns `403` (no alerts, incidents, events, health, agents; no resolve, no delete, no health test).
Wrong key or no key configured: `401`. Requests without the header behave exactly as before. When `HONEYAI_API_KEY` is set, HoneyAI writes
(`POST /api/honeyai/runs`, `POST /api/honeyai/retire`, creating HoneyAI traps) require the key; when it is not set (dev mode) they are open.
Honest limit: the rest of the MVP API has no authentication, so the key limits what the HoneyAI client can do, not what other clients can do.

### 20.3 Endpoints

GET /api/honeyai/status
{ "llm": {"mode": "auto", "effective": "ollama:llama3.2:3b" | "anthropic" | "faker",
          "ollama": {"available": true, "model": "llama3.2:3b", "detail": "..."}, "anthropic_configured": false},
  "running": false, "running_trigger": null,
  "profile": {"company": "...", "domain": "...", "departments": ["HR"], "sector": "..."},
  "active_traps": 8, "max_traps": 8, "replace_fraction": 0.3, "key_required": true }

GET /api/honeyai/trends
{ "source": "local:trends.json", "reviewed": "2026-12-05", "note": "...", "references": [{"name": "...", "url": "..."}],
  "trends": [{"id": "cloud-keys", "label": "...", "description": "...", "sources": ["..."], "weight": 3,
              "active_documents": 2, "touches": 1}] }

GET /api/honeyai/touch-stats      (real events only: `is_test = false`; never exposes alerts or incidents)
{ "trends": {"cloud-keys": {"documents": 2, "touches": 3}},
  "documents": {"HS-004": {"trend_id": "cloud-keys", "status": "active", "touches": 3, "last_touch": "2026-12-06T10:00:00Z"}} }

GET /api/honeyai/verify?ids=HS-009,HS-010      (stat only: the file is NOT opened, so it never creates a false event)
[{ "document_id": "HS-009", "file_on_disk": true, "sha256_recorded": true,
   "agent_report": "PRESENT|MISSING|UNKNOWN", "integrity": "PASSED|FAILED|UNVERIFIED", "verified": true }]

POST /api/honeyai/runs    (audit record; 201)   |   GET /api/honeyai/runs?limit=20 (newest first)
{ "run_id": "uuid", "trigger": "cron|cli|manual", "started_at": "...Z", "finished_at": "...Z", "status": "ok|partial|failed",
  "generator": "ollama:llama3.2:3b", "llm_detail": "...", "trends_source": "local:trends.json", "trends": ["cloud-keys"],
  "items": [{ "action": "created|retired|failed", "document_id": "HS-009", "filename": "...", "trend_id": "...", "trend_label": "...",
              "trend_source": "...", "generator": "...", "verification": "passed|pending|failed|null", "detail": "..." }] }

POST /api/honeyai/retire   { "document_id": "HS-001", "reason": "..." }
Soft retirement of a HoneyAI trap that was never touched: it disappears from lists/health/stats and its file is deleted after
`HONEYAI_RETIRE_GRACE` seconds (default 30, so the agent drops it from its registry first and the deletion is not an alert). Rows are kept, so
past incidents stay readable. `404` not a HoneyAI trap, `409` already retired.

POST /api/honeyai/regenerate   (no body)  -> 202 { "status": "started", "trigger": "manual" }  |  409 a run is already in progress
Starts a run in the background (the dashboard button "Regenerează acum"). Progress: `running` in `/api/honeyai/status`, result in `/api/honeyai/runs`.

Rotation rules (deterministic, explainable): ~30% of the active HoneyAI traps are replaced per run (at least one); only traps that were
never touched are retired, oldest first; new traps are drawn by trend weight x (1 + historical touches of that type), halved for types whose traps were never touched.

