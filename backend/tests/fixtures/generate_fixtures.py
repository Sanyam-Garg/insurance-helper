from __future__ import annotations

import io
from pathlib import Path

import pymupdf
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.platypus import Table, TableStyle


def create_synthetic_policy_pdf(output_path: Path) -> Path:
    """Create a 5-page synthetic policy PDF with 2-column prose, a multi-page table, ligatures, and an OCR page."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4

    def draw_hf(page_num: int, total: int = 5) -> None:
        c.setFont("Helvetica", 8)
        c.drawString(40, h - 25, "Apex Care Health Insurance - Policy Wording")
        c.drawString(40, 22, f"UIN: APEXHLIP25001 | Page {page_num} of {total}")

    # Page 1: Preamble + 2-column Definitions
    draw_hf(1)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(40, h - 65, "Section 1. Policy Preamble & Key Definitions")
    c.setFont("Helvetica", 10)
    c.drawString(40, h - 90, "This Policy covers reasonable and customary medical expenses for medically necessary hospitalization.")

    # Left column
    c.setFont("Helvetica-Bold", 11)
    c.drawString(40, h - 130, "1.1 Co-payment")
    c.setFont("Helvetica", 9.5)
    c.drawString(40, h - 148, "Co-payment means a cost-sharing requirement")
    c.drawString(40, h - 162, "where the Insured bears 10% of each claim.")
    c.drawString(40, h - 178, "It does not reduce the Sum Insured.")

    # Right column
    c.setFont("Helvetica-Bold", 11)
    c.drawString(310, h - 130, "1.2 Proportionate Deduction")
    c.setFont("Helvetica", 9.5)
    c.drawString(310, h - 148, "If you choose a room category higher than")
    c.drawString(310, h - 162, "your eligible 1% Sum Insured limit, all")
    c.drawString(310, h - 178, "associated hospital charges are reduced.")
    c.showPage()

    # Page 2: Schedule of Benefits Table
    draw_hf(2)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(40, h - 65, "Section 2. Schedule of Benefits")
    data = [
        ["Benefit Item", "Base Plan (Rs. 5 Lakhs)", "Notes"],
        ["Room Rent Limit", "Up to 1% of Sum Insured per day", "Proportionate deduction applies"],
        ["ICU Charges", "Up to 2% of Sum Insured per day", "Actuals if no room upgrade"],
        ["Cataract Surgery", "Up to Rs. 40,000 per eye", "24 months waiting period"],
        ["Kidney Stones (Calculus)", "Covered up to Sum Insured", "24 months specific illness wait"],
        ["Modern Treatments", "Capped at 50% of Sum Insured", "Includes robotic surgery"],
    ]
    tbl = Table(data, colWidths=[150, 180, 180])
    tbl.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.75, colors.black),
                ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
            ]
        )
    )
    tbl.wrapOn(c, w, h)
    tbl.drawOn(c, 40, h - 240)
    c.showPage()

    # Page 3: Waiting Periods & Ligatures
    draw_hf(3)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(40, h - 65, "Section 3. Waiting Periods")
    c.setFont("Helvetica", 10)
    c.drawString(40, h - 92, "3.1 Initial Waiting Period: 30 days from policy inception except accidental injuries.")
    c.drawString(40, h - 110, "3.2 Specified Diseases: 24 months for Hernia, Cataract, and Benign Prostatic Hypertrophy.")
    c.drawString(40, h - 128, "3.3 Pre-Existing Diseases (PED): 36 months of continuous coverage.")
    c.showPage()

    # Page 4: Exclusions
    draw_hf(4)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(40, h - 65, "Section 4. Permanent Exclusions")
    c.setFont("Helvetica", 10)
    c.drawString(40, h - 92, "4.1 Diagnostic Admission: Admission primarily for evaluation or MRI/CT scans without treatment is excluded.")
    c.drawString(40, h - 110, "4.2 Non-Payable Consumables: Gloves, masks, and syringes listed in Annexure I are not payable.")
    c.showPage()
    c.save()

    # Render a 5th page as an image-only scanned page and append via PyMuPDF
    text_doc = pymupdf.open(stream=buf.getvalue(), filetype="pdf")
    scan_src = pymupdf.open()
    sp = scan_src.new_page(width=A4[0], height=A4[1])
    sp.insert_text((50, 80), "Section 5. Endorsement Note (Scanned)", fontsize=15, fontname="helv")
    sp.insert_text((50, 120), "Moratorium Period is 60 months of continuous policy coverage.", fontsize=12, fontname="helv")
    pix = sp.get_pixmap(matrix=pymupdf.Matrix(2.0, 2.0), alpha=False)

    img_page = text_doc.new_page(width=A4[0], height=A4[1])
    img_page.insert_image(img_page.rect, pixmap=pix)
    text_doc.save(output_path)
    return output_path


if __name__ == "__main__":
    out = Path(__file__).resolve().parent / "synthetic_policy_2025.pdf"
    create_synthetic_policy_pdf(out)
    print(f"Generated {out}")
