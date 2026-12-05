import os
from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4

OUTPUT_DIR = "generated_files"
os.makedirs(OUTPUT_DIR, exist_ok=True)


def generate_canary_docx(token_id: str, filename: str, tracking_url: str, decoy_type: str) -> str:
    """Generează un fișier .docx cu un tracking pixel invizibil legat la tracking_url."""
    if not filename.endswith(".docx"):
        filename += ".docx"
    filepath = os.path.join(OUTPUT_DIR, f"{token_id}_{filename}")

    doc = Document()
    doc.add_heading("CONFIDENȚIAL - UZ INTERN EXCLUSIV", level=1)

    if decoy_type == "salaries":
        doc.add_paragraph("Raport Executiv: Grila Salarială și Bonusuri Q4 2026")
        table = doc.add_table(rows=4, cols=3)
        data = [
            ("Nume / Rol", "Departament", "Compensație Anuală"),
            ("Mihai Ionescu (CTO)", "Engineering", "145.000 EUR + 2% Equity"),
            ("Elena Radu (VP Finance)", "Finance", "128.000 EUR"),
            ("Cont Rezervă Operațională", "Treasury", "IBAN: RO49AAAA1B31007593840000"),
        ]
    else:
        doc.add_paragraph("Credențiale Infrastructură Critică & Acces Producție")
        table = doc.add_table(rows=4, cols=3)
        data = [
            ("Serviciu", "Endpoint / Host", "Token / Parolă"),
            ("AWS Root Prod", "console.aws.amazon.com", "AKIA_PROD_9928172_SECRET"),
            ("PostgreSQL Master", "db-prod-eu.internal:5432", "admin : P@ssw0rd2026!Prod"),
            ("VPN Gateway Admin", "vpn.companie.ro", "Key: HS-MASTER-9941"),
        ]

    for row_idx, row_data in enumerate(data):
        for col_idx, val in enumerate(row_data):
            table.rows[row_idx].cells[col_idx].text = val

    # Injectare relație externă de tip imagine (1x1 pixel invizibil)
    part = doc.part
    r_id = part.relate_to(
        tracking_url,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
        is_external=True,
    )

    paragraph = doc.add_paragraph()
    run = paragraph.add_run()
    xml = f"""
    <w:drawing {nsdecls("w", "wp", "a", "pic", "r")}>
      <wp:inline distT="0" distB="0" distL="0" distR="0">
        <wp:extent cx="1" cy="1"/>
        <wp:docPr id="1" name="SecurityWatermark"/>
        <a:graphic>
          <a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">
            <pic:pic>
              <pic:nvPicPr>
                <pic:cNvPr id="0" name="pixel.gif"/>
                <pic:cNvPicPr/>
              </pic:nvPicPr>
              <pic:blipFill>
                <a:blip r:link="{r_id}"/>
              </pic:blipFill>
              <pic:spPr>
                <a:xfrm><a:off x="0" y="0"/><a:ext cx="1" cy="1"/></a:xfrm>
                <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
              </pic:spPr>
            </pic:pic>
          </a:graphicData>
        </a:graphic>
      </wp:inline>
    </w:drawing>
    """
    run._r.append(parse_xml(xml))
    doc.save(filepath)
    return filepath


def generate_canary_pdf(token_id: str, filename: str, tracking_url: str, decoy_type: str) -> str:
    """Generează un fișier .pdf cu link-uri de verificare / tracking integrate."""
    if not filename.endswith(".pdf"):
        filename += ".pdf"
    filepath = os.path.join(OUTPUT_DIR, f"{token_id}_{filename}")

    c = canvas.Canvas(filepath, pagesize=A4)
    width, height = A4

    c.setFont("Helvetica-Bold", 16)
    c.drawString(50, height - 60, "STRICT CONFIDENȚIAL - DOCUMENT FINANCIAR 2026")

    c.setFont("Helvetica", 11)
    c.drawString(50, height - 100, "Acest document conține date sensibile privind achizițiile și bugetele.")
    c.drawString(50, height - 120, "Cod intern de audit: " + token_id)

    c.setFont("Helvetica-Bold", 12)
    c.drawString(50, height - 160, "Date acces conturi bancare / API:")
    c.setFont("Helvetica", 10)
    c.drawString(60, height - 180, "• Cont Operațional EUR: RO88INGB0000999988887777")
    c.drawString(60, height - 200, "• Cheie Semnare Tranzacții: live_sk_98a76b54c32d10e")

    # Link clicabil atractiv în PDF care duce la endpoint-ul de tracking
    c.setFillColorRGB(0, 0, 0.8)
    link_text = ">> Click aici pentru a descărca anexa completă cu parolele de autorizare <<"
    c.drawString(50, height - 250, link_text)
    c.linkURL(tracking_url, (50, height - 255, 450, height - 240), relative=0)

    c.save()
    return filepath