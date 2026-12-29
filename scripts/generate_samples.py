"""Generate made-up invoice PDFs for the local demo and parser holdout."""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from reportlab.lib.pagesizes import letter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from PIL import Image, ImageDraw, ImageFont, ImageFilter


CASES: dict[str, dict[str, Any]] = {
    "happy_path": dict(vendor="Acme Office Supplies", number="A-300", date="December 1, 2026", po="PO-1001", subtotal="8,000.00", shipping="200.00", tax="1,440.00", total="9,640.00", layout="two_column_header", vendor_letterhead=True),
    "split_po": dict(vendor="Northwind Packaging", number="N-502", date="December 2, 2026", po="PO-1002", subtotal="9,000.00", shipping="0.00", tax="1,620.00", total="10,620.00", layout="item_table", vendor_letterhead=True, items=[("Carton sleeves", "5,000.00"), ("Protective liners", "4,000.00")]),
    "disguised_duplicate": dict(vendor="Globex IT Services", number="GX-2041-A", date="November 18, 2026", po="PO-1003", subtotal="5,000.00", shipping="0.00", tax="900.00", total="5,900.00", layout="minimal", vendor_letterhead=True),
    "poor_scan": dict(vendor="Acme Office Supplies", number="A-301", date="December 4, 2026", po="PO-1001", subtotal="1,500.00", shipping="0.00", tax="270.00", total=None, layout="scan"),
    "exact_duplicate": dict(vendor="Globex IT Services", number="GX-2041", date="November 18, 2026", po="PO-1003", subtotal="5,000.00", shipping="0.00", tax="900.00", total="5,900.00", layout="minimal"),
    "unapproved_vendor": dict(vendor="Initech", number="I-77", date="December 5, 2026", po=None, subtotal="700.00", shipping="0.00", tax="126.00", total="826.00", layout="columns", vendor_letterhead=True),
}

HOLDOUTS: dict[str, dict[str, Any]] = {
    "holdout_receipt_style": dict(vendor="Acme Office Supplies", number="A-411", date="December 8, 2026", po="PO-1001", subtotal="250.00", shipping="10.00", tax="23.40", total="283.40", layout="receipt"),
    "holdout_remittance_style": dict(vendor="Northwind Packaging", number="N-519", date="December 9, 2026", po="PO-1002", subtotal="7,500.00", shipping="0.00", tax="1,350.00", total="8,850.00", layout="remit"),
}


def _currency(c: canvas.Canvas, y: float, label: str, value: str | None, x=60, right=535) -> float:
    c.setFont("Helvetica", 10)
    c.drawString(x, y, label)
    if value is not None:
        c.drawRightString(right, y, "$" + value)
    return y - 19


def make_digital(path: Path, d: dict[str, Any]) -> None:
    c = canvas.Canvas(str(path), pagesize=letter)
    w, h = letter
    c.setTitle("Invoice " + d["number"])
    c.setFillColorRGB(.08, .22, .34)
    c.rect(0, h - 92, w, 92, fill=1, stroke=0)
    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica-Bold", 23)
    if d.get("vendor_letterhead"):
        c.drawString(48, h - 55, d["vendor"])
        c.setFont("Helvetica-Bold", 13)
        c.drawRightString(535, h - 53, "INVOICE")
    else:
        c.drawString(48, h - 53, "INVOICE")
        c.setFont("Helvetica", 11)
        c.drawString(49, h - 73, d["vendor"])
    c.setFillColorRGB(.08, .12, .17)
    y = h - 126
    layout = d["layout"]
    if layout == "columns":
        c.setFont("Helvetica", 10)
        c.drawString(48, y, "Invoice Number: " + d["number"]); y -= 20
        c.drawString(48, y, "Invoice Date: " + d["date"]); y -= 20
        if d["po"]:
            c.drawString(48, y, "Purchase Order: " + d["po"]); y -= 28
        else:
            y -= 28
        if not d.get("vendor_letterhead"):
            c.setFont("Helvetica", 10); c.drawString(48, y, "Vendor: " + d["vendor"])
            y -= 20
        else:
            y -= 20
    elif layout == "two_column_header":
        c.setFont("Helvetica", 10)
        c.drawString(48, y, "Invoice Number: " + d["number"])
        c.drawString(320, y, "Invoice Date: " + d["date"])
        y -= 24
        c.drawString(48, y, "Purchase Order: " + d["po"])
        y -= 42
    elif layout == "minimal":
        if not d.get("vendor_letterhead"):
            c.setFont("Helvetica-Bold", 10); c.drawString(48, y, "Supplier:")
            c.setFont("Helvetica", 10); c.drawString(116, y, d["vendor"])
        else:
            c.setFont("Helvetica", 10); c.drawString(48, y, "Invoice copy for the following order")
        y -= 20; c.drawString(48, y, "Invoice Number: " + d["number"]); y -= 20
        c.drawString(48, y, "Invoice Date: " + d["date"]); y -= 20
        c.drawString(48, y, "PO Number: " + (d["po"] or "Not provided")); y -= 30
    elif layout == "item_table":
        c.setFont("Helvetica", 10)
        if not d.get("vendor_letterhead"):
            c.drawString(48, y, "Supplier: " + d["vendor"]); y -= 19
        c.drawString(48, y, "Invoice Number: " + d["number"]); y -= 19
        c.drawString(48, y, "Invoice Date: " + d["date"]); y -= 19
        c.drawString(48, y, "PO Number: " + d["po"]); y -= 33
        c.setFont("Helvetica-Bold", 10); c.drawString(48, y, "Description"); c.drawRightString(535, y, "Line Amount"); y -= 10
        c.line(48, y, 535, y); y -= 18
        c.setFont("Helvetica", 10)
        for desc, amount in d["items"]:
            c.drawString(48, y, desc); c.drawRightString(535, y, "$" + amount); y -= 20
        y -= 12
    elif layout == "receipt":
        c.setFont("Helvetica", 11)
        c.drawString(48, y, "Supplier: " + d["vendor"]); y -= 25
        c.drawString(48, y, "Invoice Date: " + d["date"]); y -= 19
        c.drawString(48, y, "Invoice Number: " + d["number"]); y -= 19
        c.drawString(48, y, "Purchase Order Number: " + d["po"]); y -= 32
    elif layout == "remit":
        c.setFont("Helvetica-Bold", 10); c.drawString(48, y, "REMIT TO / SUPPLIER"); y -= 17
        c.setFont("Helvetica", 11); c.drawString(48, y, "Supplier: " + d["vendor"]); y -= 27
        c.drawString(48, y, "Document Number: " + d["number"]); y -= 18
        c.drawString(48, y, "Date of Issue: " + d["date"]); y -= 18
        c.drawString(48, y, "Order Reference: " + d["po"]); y -= 33
    c.setStrokeColorRGB(.76, .82, .86)
    c.line(48, y, 535, y)
    y -= 28
    if layout == "remit":
        # Labeled two-column amounts with a new remittance layout.
        for label, key in (("Goods Total", "subtotal"), ("Delivery Charge", "shipping"), ("VAT", "tax"), ("Amount Due", "total")):
            y = _currency(c, y, label, d[key])
    else:
        tax_label = "Tax (18%)" if layout == "item_table" else "Tax"
        for label, key in (("Subtotal", "subtotal"), ("Shipping", "shipping"), (tax_label, "tax"), ("Invoice Total", "total")):
            y = _currency(c, y, label, d[key])
    c.setFont("Helvetica-Oblique", 8)
    c.setFillColorRGB(.35, .39, .43)
    c.drawString(48, 48, "Demo document prepared with fictional business information.")
    c.save()


def make_scan(path: Path, d: dict[str, Any]) -> None:
    width, height = 1500, 1950
    image = Image.new("RGB", (width, height), "#f5f2eb")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("arial.ttf", 48)
        small = ImageFont.truetype("arial.ttf", 38)
        bold = ImageFont.truetype("arialbd.ttf", 56)
    except OSError:
        font = ImageFont.load_default(size=48); small = ImageFont.load_default(size=38); bold = ImageFont.load_default(size=56)
    draw.text((120, 110), d["vendor"], font=bold, fill="#163247")
    draw.text((120, 245), "INVOICE", font=bold, fill="#163247")
    rows = [("Vendor: ", d["vendor"]), ("Invoice Number: ", d["number"]), ("Invoice Date: ", d["date"]), ("Purchase Order: ", d["po"]), ("Subtotal: ", "$" + d["subtotal"]), ("Shipping: ", "$" + d["shipping"]), ("Tax: ", "$" + d["tax"]), ("Invoice Total: ", None)]
    y = 390
    for label, value in rows:
        if value is None:
            draw.text((120, y), label, font=small, fill="#18222b")
            # Preserve the total label while making the amount visibly unreadable.
            draw.rectangle((500, y - 4, 1010, y + 56), fill="#c6c3be")
            draw.line((510, y + 6, 1000, y + 48), fill="#aaa7a1", width=6)
            draw.line((515, y + 48, 995, y + 2), fill="#b0ada7", width=4)
        else:
            draw.text((120, y), label + value, font=small, fill="#18222b")
        y += 125
    image = image.rotate(1.0, resample=Image.Resampling.BICUBIC, expand=False, fillcolor="#f5f2eb")
    noise = Image.effect_noise(image.size, 18).convert("RGB")
    image = Image.blend(image, noise, 0.025).filter(ImageFilter.GaussianBlur(0.45))
    image.save(path.with_suffix(".png"), dpi=(150,150))
    c = canvas.Canvas(str(path), pagesize=letter)
    c.drawImage(ImageReader(image), 36, 35, width=540, height=702)
    c.save()


def make(path: Path, d: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if d["layout"] == "scan":
        make_scan(path, d)
    else:
        make_digital(path, d)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--outdir", type=Path, default=Path(__file__).resolve().parents[1] / "data" / "samples")
    parser.add_argument("--holdouts", action="store_true", help="Generate the two separate parser holdout PDFs.")
    args = parser.parse_args()
    cases = HOLDOUTS if args.holdouts else CASES
    for name, data in cases.items():
        make(args.outdir / f"{name}.pdf", data)

if __name__ == "__main__":
    main()

