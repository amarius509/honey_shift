import os
import csv
import hashlib
from docx import Document
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas


def calculate_sha256(filepath: str) -> str:
    sha256_hash = hashlib.sha256()
    with open(filepath, "rb") as f:
        for byte_block in iter(lambda: f.read(4096), b""):
            sha256_hash.update(byte_block)
    return sha256_hash.hexdigest()


def generate_canary_csv(filepath: str, doc_id: str, department: str) -> str:
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    rows = [
        ["employee_id", "full_name", "department", "role", "gross_salary_eur", "iban"],
        ["EMP-104", "Andrei Popescu", department, "Senior Architect", "6800", "RO49AAAA1B31007593840000"],
        ["EMP-109", "Elena Ionescu", department, "Security Lead", "7200", "RO82BBBB1B31007593841122"],
        ["EMP-115", "Mihai Radu", department, "Finance Controller", "5900", "RO19CCCC1B31007593849988"],
    ]
    with open(filepath, mode="w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerows(rows)
    return calculate_sha256(filepath)


def generate_canary_docx(filepath: str, doc_id: str, department: str, tracking_url: str) -> str:
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    doc = Document()
    doc.add_heading(f"CONFIDENTIAL - {department.upper()} INTERNAL AUDIT", level=1)
    doc.add_paragraph(
        "Acest document conține date interne restricționate. Distribuirea neautorizată este strict interzisă."
    )
    doc.add_paragraph(f"Document Reference ID: {doc_id}")
    doc.add_paragraph("System Admin Credentials (Staging): admin_sec / H0n3ySh@r3_2026!")

    # Injectare tracking pixel 1x1 extern
    p = doc.add_paragraph()
    run = p.add_run()
    r_id = doc.part.relate_to(
        tracking_url,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
        is_external=True,
    )
    drawing_xml = f"""
    <w:drawing {nsdecls('w', 'wp', 'a', 'pic', 'r')}>
      <wp:inline distT="0" distB="0" distL="0" distR="0">
        <wp:extent cx="9525" cy="9525"/>
        <wp:docPr id="1" name="TrackingPixel"/>
        <a:graphic>
          <a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">
            <pic:pic>
              <pic:nvPicPr>
                <pic:cNvPr id="0" name="pixel.png"/>
                <pic:cNvPicPr/>
              </pic:nvPicPr>
              <pic:blipFill>
                <a:blip r:link="{r_id}"/>
                <a:stretch><a:fillRect/></a:stretch>
              </pic:blipFill>
              <pic:spPr>
                <a:xfrm><a:off x="0" y="0"/><a:ext cx="9525" cy="9525"/></a:xfrm>
                <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
              </pic:spPr>
            </pic:pic>
          </a:graphicData>
        </a:graphic>
      </wp:inline>
    </w:drawing>
    """
    run._r.append(parse_xml(drawing_xml))
    doc.save(filepath)
    return calculate_sha256(filepath)


def generate_canary_pdf(filepath: str, doc_id: str, department: str, tracking_url: str) -> str:
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    c = canvas.Canvas(filepath, pagesize=letter)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(72, 720, f"CONFIDENTIAL - {department.upper()} INTERNAL REPORT")
    c.setFont("Helvetica", 11)
    c.drawString(72, 695, f"Document Reference ID: {doc_id}")
    c.drawString(72, 675, "Access Restricted. For authorized audit review only.")
    c.linkURL(tracking_url, (72, 660, 300, 680), relative=0)
    c.save()
    return calculate_sha256(filepath)