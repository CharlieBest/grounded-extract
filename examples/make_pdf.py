"""Writes examples/invoice.pdf, a made-up invoice with a proper table."""

from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

ROWS = [("House red 75cl", "24", "7.40", "177.60"), ("Linen napkins (pack 50)", "6", "18.25", "109.50"),
        ("Pint glasses x48", "3", "42.50", "127.50")]


def write(path):
    c = canvas.Canvas(str(path), pagesize=A4, invariant=1)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(50, 780, "Mersey Fine Wines Ltd")
    c.setFont("Helvetica", 10)
    for y, s in [(764, "Unit 4, Canal Road, Liverpool L3"), (725, "Invoice no: INV-20417"),
                 (710, "Date: 03/04/2026"), (695, "Payment due: 03/05/2026"), (680, "PO number: PO-3308"),
                 (650, "Bill to: The Copper Lantern")]:
        c.drawString(50, y, s)
    y = 615
    for row in [("Description", "Qty", "Unit price", "Amount"), *ROWS]:
        c.drawString(50, y, row[0])
        for x, s in zip((320, 420, 520), row[1:], strict=True):
            c.drawRightString(x, y, s)
        y -= 18
    for label, s in [("Subtotal", "£414.60"), ("VAT at 20%", "£82.92"), ("Total due", "£497.52")]:
        y -= 16
        c.drawString(360, y, label)
        c.drawRightString(520, y, s)
    c.save()


if __name__ == "__main__":
    write(Path(__file__).with_name("invoice.pdf"))
