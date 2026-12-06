"""HoneyShare backend - explicația scorului de risc al unui incident (`risk_factors`).

Ideea: scorul unui incident se schimbă în câteva locuri din backend (corelarea evenimentelor,
motorul SOAR). Aici nu recalculăm scorul: după fiecare schimbare comparăm scorul stocat cu suma
punctelor deja explicate și adăugăm în `risk_factors` o intrare pentru diferență.
Astfel suma `points` din `risk_factors` este ÎNTOTDEAUNA egală cu `risk_score` (garantat și testat),
iar fiecare intrare spune de ce s-a schimbat scorul.

Format (listă de obiecte, în ordinea producerii lor):
    {"code": "EVENT_CORRELATION" | "SOAR_ANALYSIS" | "UNEXPLAINED",
     "description": "text pentru om",
     "points": 70,                      # poate fi negativ (reevaluare SOAR)
     "details": ["+35p: ...", ...]}     # factorii calculați de motorul SOAR (opțional)

Modul este separat de main.py ca să nu se suprapună cu celelalte modificări din backend.
"""
import json

RISKY_EVENT_TYPES = {"FILE_READ", "FILE_MODIFIED", "FILE_DELETED"}  # aceeași regulă ca la crearea incidentului


def _ensure_column(conn):
    cols = {r[1] for r in conn.execute("PRAGMA table_info(incidents)").fetchall()}
    if "risk_factors" not in cols:
        conn.execute("ALTER TABLE incidents ADD COLUMN risk_factors TEXT")
        conn.commit()


def ensure_schema(get_db):
    """Adaugă coloana `risk_factors` în baze de date mai vechi (idempotent)."""
    conn = get_db()
    try:
        _ensure_column(conn)
    finally:
        conn.close()


def _load(raw):
    try:
        data = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        return []
    return data if isinstance(data, list) else []


def attach(incident: dict) -> dict:
    """Pune `risk_factors` (listă) în obiectul incident întors de API. Incidentele fără
    explicație (create înainte de această funcție sau de protecția anti-flood) primesc o intrare
    care spune sincer că nu există detalii, ca suma să rămână egală cu scorul."""
    factors = _load(incident.get("risk_factors"))
    if not factors and incident.get("risk_score"):
        factors = [{
            "code": "UNEXPLAINED",
            "description": "Scor atribuit fără detalii (incident creat înainte de explicații sau de protecția anti-flood)",
            "points": incident["risk_score"],
            "details": [],
        }]
    incident["risk_factors"] = factors
    return incident


def _record(get_db, incident_id, code, describe, details=None):
    """Adaugă intrarea care acoperă diferența dintre scorul stocat și suma punctelor explicate."""
    if incident_id is None:
        return
    conn = get_db()
    try:
        _ensure_column(conn)  # ieftin; acoperă și baze de date create după pornirea serverului
        row = conn.execute(
            "SELECT risk_score, risk_factors FROM incidents WHERE incident_id = ?", (incident_id,)
        ).fetchone()
        if not row:
            return
        factors = _load(row["risk_factors"])
        delta = row["risk_score"] - sum(f.get("points", 0) for f in factors)
        if delta == 0:
            return
        factors.append({
            "code": code,
            "description": describe(delta, is_first=not factors),
            "points": delta,
            "details": details or [],
        })
        conn.execute(
            "UPDATE incidents SET risk_factors = ? WHERE incident_id = ?",
            (json.dumps(factors, ensure_ascii=False), incident_id),
        )
        conn.commit()
    finally:
        conn.close()


def record_correlation(get_db, incident_id, event_type, document_id):
    """Apelat după ce un eveniment real a fost corelat într-un incident (nou sau existent)."""
    def describe(delta, is_first):
        if is_first:
            kind = "citire/modificare/ștergere" if event_type in RISKY_EVENT_TYPES else "alt tip de acțiune"
            return f"Incident nou: {event_type} pe {document_id} ({kind}): scor de pornire {delta}"
        if delta == 15:
            return f"Încă un eveniment real în același incident ({event_type} pe {document_id}): +15"
        return f"Încă un eveniment real în același incident ({event_type} pe {document_id}): {delta:+d} (plafon 100)"
    _record(get_db, incident_id, "EVENT_CORRELATION", describe)


def record_soar(get_db, report):
    """Apelat după analiza SOAR; `report` este dicționarul întors de execute_soar_response."""
    if not report:
        return
    level, score = report.get("threat_level"), report.get("risk_score")

    def describe(delta, is_first):
        if is_first:
            return f"Analiză SOAR (nivel {level}): scor {delta}"
        if delta > 0:
            return f"Analiză SOAR (nivel {level}, scor SOAR {score}): {delta:+d} față de scorul anterior"
        return f"Reevaluare SOAR (nivel {level}, scor SOAR {score}): scorul incidentului se aliniază la analiza curentă ({delta:+d})"
    _record(get_db, report.get("incident_id"), "SOAR_ANALYSIS", describe, report.get("factors"))
