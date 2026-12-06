"""HoneyShare backend - raport de incident exportabil (GET /api/incidents/{id}/report).

Formate: `?format=md` (Markdown, implicit) sau `?format=pdf`. Răspunsul este un fișier de descărcat
(Content-Disposition: attachment). Raportul conține DOAR ce știe backend-ul: cronologia evenimentelor,
documentele-capcană (cu SHA-256), utilizatorul și procesul (dacă agentul le-a putut afla prin auditd),
explicația scorului (risk_factors) și starea incidentului. Câmpurile care nu pot fi știute de un
sistem automat (impact, măsuri luate) rămân marcate „de completat” pentru analistul uman.

Modul separat de main.py, ca să nu se suprapună cu celelalte modificări din backend.
Textele din evenimente (ex. process_name din User-Agent la pixelul canary) vin din exterior:
sunt escapate atât în Markdown, cât și în PDF.
"""
import io
import os
import unicodedata
from datetime import datetime, timezone
from xml.sax.saxutils import escape as xml_escape

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

import mitre_attack
import recommendation

try:  # explicația scorului există doar dacă modulul risk_explain este în backend
    import risk_explain
except ImportError:  # pragma: no cover
    risk_explain = None

DISCLAIMER = (
    "Raport generat automat de HoneyShare din datele aflate în backend. Este un punct de pornire pentru "
    "documentarea incidentului, nu o notificare oficială: secțiunile „de completat” trebuie completate și "
    "întregul conținut verificat de un om înainte de a fi folosit în raportări (de exemplu NIS2)."
)
MAX_EVENTS = 500


# ---------------------------------------------------------------- date
def collect_report_data(conn, incident_id: int):
    inc = conn.execute("SELECT * FROM incidents WHERE incident_id = ?", (incident_id,)).fetchone()
    if not inc:
        return None
    incident = dict(inc)
    if risk_explain:
        risk_explain.attach(incident)
    else:
        incident["risk_factors"] = []

    events = [dict(e) for e in conn.execute(
        "SELECT * FROM events WHERE incident_id = ? AND is_test = 0 ORDER BY timestamp ASC, rowid ASC LIMIT ?",
        (incident_id, MAX_EVENTS),
    ).fetchall()]

    documents = []
    for doc_id in sorted({e["document_id"] for e in events}):
        row = conn.execute("SELECT * FROM documents WHERE document_id = ?", (doc_id,)).fetchone()
        documents.append(dict(row) if row else {"document_id": doc_id, "filename": None, "path": None, "sha256": None})

    agent = conn.execute("SELECT * FROM agents WHERE agent_id = ?", (incident["agent_id"],)).fetchone()
    return {
        "incident": incident,
        "recommendation": recommendation.for_incident(conn, incident, events),
        "mitre": mitre_attack.build(incident, events),
        "events": events,
        "documents": documents,
        "agent": dict(agent) if agent else None,
        "users": sorted({e["username"] for e in events if e["username"]}),
        "processes": sorted({e["process_name"] for e in events if e["process_name"]}),
        "source_ips": sorted({e["source_ip"] for e in events if e.get("source_ip")} | ({incident["source_ip"]} if incident.get("source_ip") else set())),
        "sources": sorted({e["source"] for e in events if e["source"]}),
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


# ---------------------------------------------------------------- Markdown
def md(value) -> str:
    """Text sigur pentru Markdown: fără HTML, fără rupere de tabel sau de rând."""
    if value is None or value == "":
        return "-"
    text = str(value).replace("\r", " ").replace("\n", " ")
    for ch in ("\\", "|", "`", "<", ">", "*", "[", "]"):
        text = text.replace(ch, "\\" + ch)
    return text


def mitre_markdown(m: dict) -> list:
    """Secțiunea 2.1 (MITRE ATT&CK, orientativ). Numerotarea 2.1 păstrează restul secțiunilor neschimbate."""
    lines = ["", "## 2.1 Tehnici MITRE ATT&CK (orientativ)", "", f"_{md(m['note'])}_", ""]
    if not m["techniques"]:
        return lines + ["Nicio tehnică asociată evenimentelor acestui incident."]
    lines += ["| Tehnică | Nume | Tactică | Dovezi |", "| --- | --- | --- | --- |"]
    for t in m["techniques"]:
        lines.append(f"| [{t['id']}]({t['url']}) | {md(t['name'])} | {md(t['tactic'])} | {md('; '.join(t['evidence']) or None)} |")
    lines += ["", f"Lanț de atac (orientativ): {md(m['chain_summary'])}"]
    return lines


def build_markdown(d: dict) -> str:
    inc = d["incident"]
    lines = [
        f"# Raport incident #{inc['incident_id']}",
        "",
        f"> {DISCLAIMER}",
        "",
        f"Generat la: {d['generated_at']} (UTC)",
        "",
        "## 1. Rezumat",
        "",
        "| Câmp | Valoare |",
        "| --- | --- |",
        f"| Incident | #{inc['incident_id']} |",
        f"| Descriere | {md(inc.get('summary'))} |",
        f"| Stare | {md(inc.get('status'))} |",
        f"| Severitate | {md(inc.get('severity'))} |",
        f"| Scor de risc | {md(inc.get('risk_score'))} / 100 |",
        f"| Prima / ultima activitate | {md(inc.get('first_seen'))} → {md(inc.get('last_seen'))} |",
        f"| Evenimente corelate | {md(inc.get('event_count'))} ({len(d['events'])} incluse în raport) |",
        f"| Agent | {md(inc.get('agent_id'))} |",
        f"| Utilizatori observați | {md(', '.join(d['users']) if d['users'] else None)} |",
        f"| Procese observate | {md(', '.join(d['processes']) if d['processes'] else None)} |",
        f"| IP sursă | {md(', '.join(d['source_ips']) if d['source_ips'] else 'local / necunoscut')} |",
        "",
        "## 2. De ce acest scor",
        "",
    ]
    for f in inc["risk_factors"]:
        lines.append(f"- **{int(f.get('points', 0)):+d}** {md(f.get('description'))}")
        for detail in f.get("details") or []:
            lines.append(f"  - {md(detail)}")
    if not inc["risk_factors"]:
        lines.append("Explicația scorului nu este disponibilă.")
    lines += mitre_markdown(d["mitre"])
    rec = d["recommendation"]
    lines += [
        "",
        "## 3. Recomandare de răspuns",
        "",
        f"**{md(rec['label'])}** (prioritate: {md(rec['priority'])})",
        "",
    ]
    lines += [f"- {md(r)}" for r in rec["reasons"]]
    lines += ["", "Pași sugerați:", ""] + [f"{i}. {md(x)}" for i, x in enumerate(rec["steps"], 1)]
    lines += ["", f"_{md(rec['note'])}_"]
    lines += ["", "## 4. Documente-capcană implicate", ""]
    if d["documents"]:
        lines += ["| ID | Fișier | Cale | SHA-256 la creare |", "| --- | --- | --- | --- |"]
        for doc in d["documents"]:
            lines.append(f"| {md(doc['document_id'])} | {md(doc.get('filename'))} | {md(doc.get('path'))} | `{doc.get('sha256') or '-'}` |")
    else:
        lines.append("Niciun document asociat.")
    lines += ["", "## 5. Cronologie", ""]
    if d["events"]:
        lines += ["| Moment (UTC) | Eveniment | Document | Utilizator | IP sursă | Proces | Sursă |", "| --- | --- | --- | --- | --- | --- | --- |"]
        for e in d["events"]:
            lines.append(f"| {md(e['timestamp'])} | {md(e['event_type'])} | {md(e['document_id'])} | {md(e.get('username'))} | {md(e.get('source_ip') or 'local / necunoscut')} | {md(e.get('process_name'))} | {md(e.get('source'))} |")
    else:
        lines.append("Niciun eveniment real asociat.")
    lines += [
        "",
        "## 6. Cum a fost detectat și limite",
        "",
        f"- Surse de evenimente: {md(', '.join(d['sources']) if d['sources'] else None)}.",
        "- `inotify` arată ce s-a întâmplat cu fișierul; utilizatorul și procesul apar doar când sursa include `auditd`. Un `-` înseamnă necunoscut, nu absent.",
        "- `IP sursă` apare doar când accesul a venit dintr-o sesiune remote (SSH, aflat din auditd) sau prin pixelul canary dintr-un document deschis în altă parte; „local / necunoscut” înseamnă că nu se poate afla (acces local, fără auditd sau sesiune negăsită).",
        "- Un eveniment `FILE_OPENED` arată că fișierul a fost deschis, nu neapărat că i s-a citit conținutul.",
        "- Evenimentele de test HoneyHealth nu sunt incluse.",
    ]
    if d["agent"]:
        lines.append(f"- Agent {md(d['agent']['agent_id'])}: gazdă {md(d['agent']['hostname'])}, ultimul heartbeat {md(d['agent']['last_heartbeat'])}.")
    lines += [
        "",
        "## 7. Evaluare și răspuns (de completat de analist)",
        "",
        "- Impact asupra datelor și serviciilor: _de completat_",
        "- Măsuri luate: _de completat_",
        "- Cauza probabilă: _de completat_",
        f"- Stare în HoneyShare: {md(inc.get('status'))}",
        "",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------- PDF
_FONT_CANDIDATES = [
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ("/usr/share/fonts/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"),
    ("C:\\Windows\\Fonts\\arial.ttf", "C:\\Windows\\Fonts\\arialbd.ttf"),
]


def _register_fonts():
    """(nume_normal, nume_bold, suportă_diacritice). Fără font TTF, folosim Helvetica și scoatem diacriticele."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    for regular, bold in _FONT_CANDIDATES:
        if os.path.exists(regular) and os.path.exists(bold):
            try:
                pdfmetrics.registerFont(TTFont("HS-Regular", regular))
                pdfmetrics.registerFont(TTFont("HS-Bold", bold))
                return "HS-Regular", "HS-Bold", True
            except Exception:
                continue
    return "Helvetica", "Helvetica-Bold", False


def _ascii(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


def build_pdf(d: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    regular, bold, unicode_ok = _register_fonts()

    def t(value):  # text sigur pentru Paragraph (XML) și pentru fontul disponibil
        s = "-" if value is None or value == "" else str(value)
        return xml_escape(s if unicode_ok else _ascii(s))

    body = ParagraphStyle("body", fontName=regular, fontSize=9, leading=12)
    small = ParagraphStyle("small", parent=body, fontSize=7.5, leading=9.5)
    h1 = ParagraphStyle("h1", parent=body, fontName=bold, fontSize=16, leading=20, spaceAfter=6)
    h2 = ParagraphStyle("h2", parent=body, fontName=bold, fontSize=11.5, leading=15, spaceBefore=10, spaceAfter=4)
    inc = d["incident"]

    def table(rows, widths, header=True):
        data = [[Paragraph(t(c), small if header else body) for c in row] for row in rows]
        tbl = Table(data, colWidths=widths, repeatRows=1 if header else 0)
        style = [("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP")]
        if header:
            style.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e5e7eb")))
        tbl.setStyle(TableStyle(style))
        return tbl

    story = [
        Paragraph(t(f"Raport incident #{inc['incident_id']}"), h1),
        Paragraph(t(DISCLAIMER), small),
        Paragraph(t(f"Generat la: {d['generated_at']} (UTC)"), small),
        Paragraph(t("1. Rezumat"), h2),
        table([
            ["Descriere", inc.get("summary")],
            ["Stare", inc.get("status")],
            ["Severitate", inc.get("severity")],
            ["Scor de risc", f"{inc.get('risk_score')} / 100"],
            ["Prima / ultima activitate", f"{inc.get('first_seen')} -> {inc.get('last_seen')}"],
            ["Evenimente corelate", f"{inc.get('event_count')} ({len(d['events'])} incluse)"],
            ["Agent", inc.get("agent_id")],
            ["Utilizatori observați", ", ".join(d["users"]) or None],
            ["Procese observate", ", ".join(d["processes"]) or None],
            ["IP sursă", ", ".join(d["source_ips"]) or "local / necunoscut"],
        ], [45 * mm, 125 * mm], header=False),
        Paragraph(t("2. De ce acest scor"), h2),
    ]
    for f in inc["risk_factors"]:
        story.append(Paragraph(t(f"{int(f.get('points', 0)):+d}  {f.get('description')}"), body))
        for detail in f.get("details") or []:
            story.append(Paragraph("&nbsp;&nbsp;&nbsp;&nbsp;- " + t(detail), small))
    if not inc["risk_factors"]:
        story.append(Paragraph(t("Explicația scorului nu este disponibilă."), body))

    mitre = d["mitre"]
    story.append(Paragraph(t("2.1 Tehnici MITRE ATT&CK (orientativ)"), h2))
    story.append(Paragraph(t(mitre["note"]), small))
    if mitre["techniques"]:
        story.append(table(
            [["Tehnică", "Nume", "Tactică", "Dovezi"]]
            + [[x["id"], x["name"], x["tactic"], "; ".join(x["evidence"])] for x in mitre["techniques"]],
            [20 * mm, 55 * mm, 30 * mm, 65 * mm]))
        story.append(Paragraph(t(f"Lanț de atac (orientativ): {mitre['chain_summary']}"), body))
    else:
        story.append(Paragraph(t("Nicio tehnică asociată evenimentelor acestui incident."), body))

    rec = d["recommendation"]
    story.append(Paragraph(t("3. Recomandare de răspuns"), h2))
    story.append(Paragraph(t(f"{rec['label']} (prioritate: {rec['priority']})"), ParagraphStyle("rec", parent=body, fontName=bold)))
    for reason in rec["reasons"]:
        story.append(Paragraph(t("- " + reason), body))
    for i, step in enumerate(rec["steps"], 1):
        story.append(Paragraph(t(f"{i}. {step}"), small))
    story.append(Paragraph(t(rec["note"]), small))

    story.append(Paragraph(t("4. Documente-capcană implicate"), h2))
    if d["documents"]:
        story.append(table(
            [["ID", "Fișier", "SHA-256 la creare"]] + [[x["document_id"], x.get("filename"), x.get("sha256")] for x in d["documents"]],
            [20 * mm, 50 * mm, 100 * mm]))
    else:
        story.append(Paragraph(t("Niciun document asociat."), body))

    story.append(Paragraph(t("5. Cronologie"), h2))
    if d["events"]:
        story.append(table(
            [["Moment (UTC)", "Eveniment", "Doc.", "Utilizator", "IP sursă", "Proces", "Sursă"]]
            + [[e["timestamp"], e["event_type"], e["document_id"], e.get("username"), e.get("source_ip") or "local / necunoscut", e.get("process_name"), e.get("source")] for e in d["events"]],
            [34 * mm, 24 * mm, 13 * mm, 20 * mm, 26 * mm, 28 * mm, 25 * mm]))
    else:
        story.append(Paragraph(t("Niciun eveniment real asociat."), body))

    story += [
        Paragraph(t("6. Cum a fost detectat și limite"), h2),
        Paragraph(t(f"Surse de evenimente: {', '.join(d['sources']) or '-'}."), body),
        Paragraph(t("inotify arată ce s-a întâmplat cu fișierul; utilizatorul și procesul apar doar când sursa include auditd. "
                    "Un '-' înseamnă necunoscut. IP sursă apare doar pentru sesiuni remote (SSH, din auditd) sau pixel canary; "
                    "'local / necunoscut' = nu se poate afla. FILE_OPENED arată că fișierul a fost deschis, nu neapărat că i s-a citit conținutul. "
                    "Evenimentele de test HoneyHealth nu sunt incluse."), body),
        Paragraph(t("7. Evaluare și răspuns (de completat de analist)"), h2),
        Paragraph(t("Impact asupra datelor și serviciilor: de completat"), body),
        Paragraph(t("Măsuri luate: de completat"), body),
        Paragraph(t("Cauza probabilă: de completat"), body),
        Spacer(1, 4),
        Paragraph(t(f"Stare în HoneyShare: {inc.get('status')}"), body),
    ]
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                      title=f"Raport incident #{inc['incident_id']}").build(story)
    return buf.getvalue()


# ---------------------------------------------------------------- endpoint
def create_router(get_db) -> APIRouter:
    router = APIRouter()

    @router.get("/api/incidents/{incident_id}/report")
    def incident_report(incident_id: int, format: str = "md"):
        fmt = (format or "md").lower()
        if fmt not in ("md", "pdf"):
            raise HTTPException(status_code=400, detail="Invalid format. Use md or pdf.")
        conn = get_db()
        try:
            data = collect_report_data(conn, incident_id)
        finally:
            conn.close()
        if data is None:
            raise HTTPException(status_code=404, detail="Incident not found")
        filename = f"honeyshare-incident-{incident_id}.{fmt}"
        headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
        if fmt == "pdf":
            return Response(content=build_pdf(data), media_type="application/pdf", headers=headers)
        return Response(content=build_markdown(data), media_type="text/markdown; charset=utf-8", headers=headers)

    return router
