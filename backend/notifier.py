"""HoneyShare backend - alerte instant pe Telegram (opțional, doar dacă e configurat în .env).

Configurare (fișierul `.env` din rădăcina proiectului, ignorat de Git; vezi `.env.example`):
    TELEGRAM_BOT_TOKEN=123456:ABC...     # de la @BotFather
    TELEGRAM_CHAT_ID=123456789           # din https://api.telegram.org/bot<TOKEN>/getUpdates

Reguli:
- Se trimit doar alerte pentru incidente REALE (evenimentele is_test și duplicatele nu ajung aici).
- Anti-spam (alert fatigue): o alertă când apare un incident nou și încă una dacă severitatea lui crește
  (low -> medium -> high). Evenimentele următoare din același incident nu mai trimit nimic.
- Trimiterea nu poate bloca sau strica salvarea evenimentului: se rulează în fundal, cu timeout, iar orice
  eroare este doar logată. Token-ul nu apare niciodată în loguri sau în răspunsuri.
- Mesajul conține doar metadate (document, tip eveniment, scor, utilizator, proces, IP, link), niciodată
  conținut de fișier. Textul este simplu (fără Markdown/HTML), deci valorile din evenimente nu pot "sparge" mesajul.
- Starea anti-spam e în memorie: după repornirea backend-ului, un incident deschis poate trimite din nou o alertă.
"""
import logging
import os
import threading
import time

import requests
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".env"))

log = logging.getLogger("honeyshare.notifier")

TIMEOUT_SECONDS = 3
TEST_MIN_INTERVAL_SECONDS = 5  # evită spam-ul prin butonul/endpointul de test
SEVERITY_RANK = {"low": 1, "medium": 2, "high": 3}

_lock = threading.Lock()
_notified = {}  # incident_id -> rangul severității pentru care s-a trimis ultima alertă
_last_test = 0.0


def _credentials():
    return os.environ.get("TELEGRAM_BOT_TOKEN", "").strip(), os.environ.get("TELEGRAM_CHAT_ID", "").strip()


def is_configured() -> bool:
    token, chat_id = _credentials()
    return bool(token and chat_id)


def reset_state():
    """Folosit în teste."""
    global _last_test
    with _lock:
        _notified.clear()
        _last_test = 0.0


def send_telegram(text: str) -> str:
    """Trimite un mesaj. Întoarce 'sent', 'not_configured' sau 'failed' (nu ridică excepții)."""
    token, chat_id = _credentials()
    if not (token and chat_id):
        return "not_configured"
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text, "disable_web_page_preview": True},
            timeout=TIMEOUT_SECONDS,
        )
    except requests.RequestException as e:
        # nu logăm excepția întreagă: mesajul ei conține URL-ul cu token
        log.warning("Telegram indisponibil: %s", e.__class__.__name__)
        return "failed"
    if r.status_code != 200:
        log.warning("Telegram a respins mesajul: HTTP %s", r.status_code)
        return "failed"
    return "sent"


def _clean(value, limit=80):
    s = " ".join(str(value).split()) if value not in (None, "") else "necunoscut"
    return s if len(s) <= limit else s[: limit - 1] + "…"


def build_message(incident: dict, event: dict, dashboard_url: str) -> str:
    sev = str(incident.get("severity") or "low").upper()
    ip = event.get("source_ip")
    return "\n".join([
        f"🚨 HoneyShare: incident #{incident.get('incident_id')} ({sev}, risc {incident.get('risk_score')}/100)",
        f"Document: {_clean(event.get('document_id'))}",
        f"Eveniment: {_clean(event.get('event_type'))} (sursa: {_clean(event.get('source'))})",
        f"Utilizator: {_clean(event.get('username'))} · Proces: {_clean(event.get('process_name'))}",
        f"IP sursă: {_clean(ip) if ip else 'local sau necunoscut'}",
        f"Dashboard: {dashboard_url}",
    ])


def should_notify(incident_id, severity) -> bool:
    """True la incident nou sau la creșterea severității; reține decizia."""
    rank = SEVERITY_RANK.get(str(severity or "low").lower(), 1)
    with _lock:
        previous = _notified.get(incident_id, 0)
        if rank > previous:
            _notified[incident_id] = rank
            return True
    return False


def notify_incident(get_db, incident_id, event: dict, dashboard_url: str):
    """Apelată în fundal după un eveniment REAL. Nu ridică niciodată excepții."""
    try:
        if incident_id is None or not is_configured():
            return
        conn = get_db()
        try:
            row = conn.execute("SELECT * FROM incidents WHERE incident_id = ?", (incident_id,)).fetchone()
        finally:
            conn.close()
        if row is None or not should_notify(incident_id, row["severity"]):
            return
        send_telegram(build_message(dict(row), event, dashboard_url))
    except Exception as e:  # alerta nu are voie să strice fluxul de evenimente
        log.warning("notificare eșuată: %s", e.__class__.__name__)


def send_test_alert(dashboard_url: str) -> str:
    """Alertă de TEST (marcată clar, nu e incident). 'rate_limited' dacă e apelată prea des."""
    global _last_test
    with _lock:
        now = time.monotonic()
        if _last_test and now - _last_test < TEST_MIN_INTERVAL_SECONDS:
            return "rate_limited"
        _last_test = now
    return send_telegram(
        "🧪 TEST HoneyShare: canalul de alerte funcționează.\n"
        "Acesta NU este un incident real.\n"
        f"Dashboard: {dashboard_url}"
    )
