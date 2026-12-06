"""HoneyShare backend - IP sursă (de unde a venit accesul).

Câmpul `source_ip` este OPȚIONAL și aditiv în contractul API: fără el totul merge ca înainte.
Cine îl completează:
- agentul, când accesul vine dintr-o sesiune SSH (aflat din auditd); local sau necunoscut -> null;
- backend-ul, la pixelul canary /track/{document_id}: adresa clientului care a cerut pixelul;
- backend-ul, la blocarea anti-flood (BACKEND-GUARD): adresa blocată, salvată pe incident.

Valorile primite din exterior sunt validate: orice nu este o adresă IP validă devine null
(nu se stochează text arbitrar în câmpul care ajunge în dashboard și în rapoarte).
"""
import ipaddress
from typing import Optional


def normalize_ip(value) -> Optional[str]:
    """Adresa IP în formă canonică (text) sau None dacă nu este o adresă IP validă."""
    if value is None:
        return None
    try:
        return str(ipaddress.ip_address(str(value).strip()))
    except ValueError:
        return None


def ensure_columns(conn):
    """Adaugă coloanele `source_ip` în baze de date mai vechi (idempotent)."""
    for table in ("events", "incidents"):
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if "source_ip" not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN source_ip TEXT")
    conn.commit()


def ips_of(events, extra=None) -> list:
    """IP-urile distincte (sortate) din evenimentele reale, plus `extra` (ex. IP-ul blocat de guard)."""
    found = {e["source_ip"] for e in events if e.get("source_ip") and not e.get("is_test")}
    if extra:
        found.add(extra)
    return sorted(found)


def attach_to_incidents(conn, incidents: list) -> list:
    """Pune `source_ips` (listă, poate fi goală) pe fiecare incident din listă."""
    ids = [i["incident_id"] for i in incidents]
    by_incident = {i: set() for i in ids}
    if ids:
        marks = ",".join("?" * len(ids))
        for r in conn.execute(
            f"SELECT incident_id, source_ip FROM events WHERE incident_id IN ({marks}) "
            "AND is_test = 0 AND source_ip IS NOT NULL", ids,
        ).fetchall():
            by_incident[r["incident_id"]].add(r["source_ip"])
    for inc in incidents:
        ips = set(by_incident[inc["incident_id"]])
        if inc.get("source_ip"):
            ips.add(inc["source_ip"])
        inc["source_ips"] = sorted(ips)
    return incidents
