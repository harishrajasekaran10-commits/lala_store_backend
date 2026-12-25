# utils/report_generator.py
import csv
import io
from datetime import datetime
from typing import List, Dict, Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer,
)


def _price(p: Dict[str, Any]) -> float:
    try:
        v = p.get("sellingPrice")
        if v is None:
            v = p.get("price")
        return float(v) if v is not None else 0.0
    except (TypeError, ValueError):
        return 0.0


def _safe_text(value: Any, max_len: int = 200) -> str:
    """Collapse whitespace/newlines and truncate so a cell never explodes."""
    s = "" if value is None else str(value)
    # Collapse any \r\n, \n, \t into single spaces
    s = " ".join(s.replace("\r", " ").replace("\n", " ").replace("\t", " ").split())
    if len(s) > max_len:
        s = s[: max_len - 1] + "…"
    return s


def build_csv(products: List[Dict[str, Any]], seller_id: str) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["Name", "Category", "Price", "Stock", "Status", "Barcode", "Unit"]
    )
    for p in products:
        writer.writerow([
            _safe_text(p.get("name", "")),
            _safe_text(p.get("category", "")),
            _price(p),
            p.get("stock", 0),
            _safe_text(p.get("status", "")),
            _safe_text(p.get("barcode", "")),
            _safe_text(p.get("unit", "")),
        ])
    return ("\uFEFF" + buf.getvalue()).encode("utf-8")


def build_pdf(
    products: List[Dict[str, Any]],
    seller_id: str,
    shop_name: str = "",
) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
        title="Product Report",
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "Title",
        parent=styles["Heading1"],
        fontSize=18,
        spaceAfter=4,
        textColor=colors.HexColor("#0f172a"),
    )
    meta_style = ParagraphStyle(
        "Meta",
        parent=styles["Normal"],
        fontSize=9,
        textColor=colors.HexColor("#64748b"),
    )

    # ✅ Small style for table cells — auto-wraps long text
    cell_style = ParagraphStyle(
        "Cell",
        parent=styles["Normal"],
        fontSize=8.5,
        leading=11,
        textColor=colors.HexColor("#0f172a"),
    )
    head_style = ParagraphStyle(
        "Head",
        parent=styles["Normal"],
        fontSize=9,
        leading=11,
        textColor=colors.white,
        fontName="Helvetica-Bold",
    )

    def P(value: Any, style=cell_style) -> Paragraph:
        """Always wrap text in Paragraph so reportlab can size it."""
        return Paragraph(_safe_text(value), style)

    generated_at = datetime.utcnow().strftime("%d %b %Y, %I:%M %p UTC")
    header_label = shop_name or seller_id

    story = [
        Paragraph("Product Report", title_style),
        Paragraph(
            f"{header_label} &nbsp;|&nbsp; Generated: {generated_at} "
            f"&nbsp;|&nbsp; Products: {len(products)}",
            meta_style,
        ),
        Spacer(1, 8),
    ]

    # ✅ Wrap every cell in Paragraph
    head = [[
        Paragraph("#", head_style),
        Paragraph("Name", head_style),
        Paragraph("Category", head_style),
        Paragraph("Price (₹)", head_style),
        Paragraph("Stock", head_style),
        Paragraph("Status", head_style),
        Paragraph("Barcode", head_style),
    ]]

    body = []
    for i, p in enumerate(products, start=1):
        body.append([
            Paragraph(str(i), cell_style),
            P(p.get("name", "")),
            P(p.get("category", "")),
            Paragraph(f"{_price(p):,.2f}", cell_style),
            Paragraph(str(p.get("stock", 0)), cell_style),
            P(p.get("status", "")),
            P(p.get("barcode", "")),
        ])

    if not body:
        body = [[
            Paragraph("", cell_style),
            Paragraph("No products found", cell_style),
            Paragraph("", cell_style),
            Paragraph("", cell_style),
            Paragraph("", cell_style),
            Paragraph("", cell_style),
            Paragraph("", cell_style),
        ]]

    table = Table(
        head + body,
        colWidths=[12 * mm, 60 * mm, 45 * mm, 28 * mm, 18 * mm, 25 * mm, 55 * mm],
        repeatRows=1,
    )
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2563eb")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 9),
        ("ALIGN", (0, 0), (-1, 0), "LEFT"),
        ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 1), (-1, -1), 8.5),
        ("TEXTCOLOR", (0, 1), (-1, -1), colors.HexColor("#0f172a")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f5f7fa")]),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (3, 1), (4, -1), "RIGHT"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(table)

    doc.build(story)
    return buf.getvalue()