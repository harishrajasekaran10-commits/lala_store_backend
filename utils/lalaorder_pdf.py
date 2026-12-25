# utils/lala_pdf.py
#
# Order PDF generation only. No WhatsApp / network code lives here.
# Multi-language: each run of text is rendered with a font that matches its script.

import os
import json
import tempfile
from xml.sax.saxutils import escape
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    KeepTogether,
)

from models.lala_store_product import LalaStoreProduct

# Optional: Arabic / Hebrew shaping + right-to-left ordering.
# pip install arabic-reshaper python-bidi
try:
    import arabic_reshaper
    from bidi.algorithm import get_display
    _HAS_RTL_LIBS = True
except Exception:
    _HAS_RTL_LIBS = False

# Set to False if your ReportLab setup already shapes / reorders RTL text.
RTL_FIXUP = True


# ----------------------------------------------------------------
# Small helpers (also imported by utils/lala_whatsapp.py)
# ----------------------------------------------------------------

def _safe_float(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _line_name(line: dict) -> str:
    if not isinstance(line, dict):
        return "Item"

    nested = (
        line.get("product")
        or line.get("productDetails")
        or line.get("productData")
        or line.get("productInfo")
        or {}
    )
    nested_name = nested.get("name") if isinstance(nested, dict) else ""

    return str(
        line.get("name")
        or line.get("title")
        or line.get("productName")
        or nested_name
        or "Item"
    )


_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine",
         "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen",
         "Seventeen", "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _below_hundred(n: int) -> str:
    if n < 20:
        return _ONES[n]
    return _TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else "")


def _number_words(n: int) -> str:
    """Indian numbering: Crore / Lakh / Thousand / Hundred."""
    if n == 0:
        return "Zero"
    parts = []
    for size, label in ((10000000, "Crore"), (100000, "Lakh"), (1000, "Thousand")):
        chunk, n = divmod(n, size)
        if chunk:
            text = _number_words(chunk) if size == 10000000 else _below_hundred(chunk)
            parts.append(f"{text} {label}")
    hundreds, rest = divmod(n, 100)
    if hundreds:
        parts.append(f"{_ONES[hundreds]} Hundred")
    if rest:
        if parts:
            parts.append("And")
        parts.append(_below_hundred(rest))
    return " ".join(parts)


def _amount_in_words(value) -> str:
    amount = round(_safe_float(value), 2)
    rupees = int(amount)
    paise = int(round((amount - rupees) * 100))
    text = f"Rupees {_number_words(rupees)}"
    if paise:
        text += f" And {_number_words(paise)} Paise"
    return text + " Only"


# ----------------------------------------------------------------
# Delivery speeds (same rules as the cart and the Orders page)
# ----------------------------------------------------------------
#   Standard : Rs 40 per item, free when the seller's order is Rs 499 or more
#   Two-Day  : Rs 59 per item
#   One-Day  : Rs 79 per item
#   Same-Day : Rs 99 per item
# "per item" means per unit (3 units of one product = 3 items).

FREE_STANDARD_MIN = 499

# key -> (title, per item charge)
_DELIVERY_SPEEDS = {
    "standard": ("Standard Delivery", 40),
    "two-day": ("Two-Day Delivery", 59),
    "one-day": ("One-Day Delivery", 79),
    "same-day": ("Same-Day Delivery", 99),
}


def _order_item_count(order: dict) -> int:
    """Total units in the order."""
    total = 0.0
    for line in (order.get("lines") or []):
        if isinstance(line, dict):
            total += _safe_float(line.get("qty", line.get("quantity", 1))) or 1
    return int(total)


def _delivery_speed(order: dict):
    """(key, title, per item charge) for the order, or None when unknown.

    New orders carry `deliverySpeed`. Older orders are worked out from the
    saved delivery fee and the item count.
    """
    saved = str(order.get("deliverySpeed") or "").strip().lower()
    if saved in _DELIVERY_SPEEDS:
        title, per_item = _DELIVERY_SPEEDS[saved]
        return saved, title, per_item

    fee = _safe_float(order.get("fee"))
    qty = _order_item_count(order)

    if fee == 0:
        title, per_item = _DELIVERY_SPEEDS["standard"]
        return "standard", title, per_item

    if qty > 0 and fee % qty == 0:
        rate = int(fee // qty)
        for key, (title, per_item) in _DELIVERY_SPEEDS.items():
            if per_item == rate:
                return key, title, per_item
    return None


def _delivery_note(order: dict) -> str:
    """Short text for the delivery fee row, e.g. 'Two-Day Delivery · 3 items × ₹59'."""
    speed = _delivery_speed(order)
    if not speed:
        return ""
    _key, title, per_item = speed
    fee = _safe_float(order.get("fee"))
    qty = _order_item_count(order)
    if fee == 0:
        return f"Free {title} on orders of ₹{FREE_STANDARD_MIN} and above"
    return f"{title} · {qty} item{'' if qty == 1 else 's'} × ₹{per_item}"


# ----------------------------------------------------------------
# Font registration (multi-script)
# ----------------------------------------------------------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def font_path(file):
    return os.path.join(BASE_DIR, "fonts", file)


def safe_register(name, file):
    path = font_path(file)
    if os.path.exists(path):
        try:
            pdfmetrics.registerFont(TTFont(name, path))
            return True
        except Exception as e:
            print(f"Could not load font {file}: {e}")
            return False
    print(f"Missing font: {file}")
    return False


# Base font (Latin / Cyrillic / Greek)
safe_register("NotoSans", "NotoSans-Regular.ttf")
safe_register("NotoSans-Bold", "NotoSans-Bold.ttf")
pdfmetrics.registerFontFamily(
    "NotoSans",
    normal="NotoSans",
    bold="NotoSans-Bold",
    italic="NotoSans",
    boldItalic="NotoSans-Bold",
)

# script key -> (regular name, regular file, bold name, bold file)
_SCRIPT_FONTS = {
    "devanagari": ("NotoSansDevanagari", "NotoSansDevanagari-Regular.ttf", "NotoSansDevanagari-Bold", "NotoSansDevanagari-Bold.ttf"),
    "bengali":    ("NotoSansBengali",    "NotoSansBengali-Regular.ttf",    "NotoSansBengali-Bold",    "NotoSansBengali-Bold.ttf"),
    "gurmukhi":   ("NotoSansGurmukhi",   "NotoSansGurmukhi-Regular.ttf",   "NotoSansGurmukhi-Bold",   "NotoSansGurmukhi-Bold.ttf"),
    "gujarati":   ("NotoSansGujarati",   "NotoSansGujarati-Regular.ttf",   "NotoSansGujarati-Bold",   "NotoSansGujarati-Bold.ttf"),

    "tamil":      ("NotoSansTamil",      "NotoSansTamil-Regular.ttf",      "NotoSansTamil-Bold",      "NotoSansTamil-Bold.ttf"),
    "telugu":     ("NotoSansTelugu",     "NotoSansTelugu-Regular.ttf",     "NotoSansTelugu-Bold",     "NotoSansTelugu-Bold.ttf"),
    "kannada":    ("NotoSansKannada",    "NotoSansKannada-Regular.ttf",    "NotoSansKannada-Bold",    "NotoSansKannada-Bold.ttf"),
    "malayalam":  ("NotoSansMalayalam",  "NotoSansMalayalam-Regular.ttf",  "NotoSansMalayalam-Bold",  "NotoSansMalayalam-Bold.ttf"),

    "arabic":     ("NotoSansArabic",     "NotoSansArabic-Regular.ttf",     "NotoSansArabic-Bold",     "NotoSansArabic-Bold.ttf"),

}

# script key -> (regular font name, bold font name)
_FONT_MAP = {"base": ("NotoSans", "NotoSans-Bold")}

for _key, (_reg, _reg_file, _bold, _bold_file) in _SCRIPT_FONTS.items():
    if safe_register(_reg, _reg_file):
        _has_bold = safe_register(_bold, _bold_file)
        _bold_name = _bold if _has_bold else _reg
        _FONT_MAP[_key] = (_reg, _bold_name)
        pdfmetrics.registerFontFamily(
            _reg, normal=_reg, bold=_bold_name, italic=_reg, boldItalic=_bold_name,
        )

# CJK: built-in CID fonts (no font files needed, no bold variant)
for _key, _cid in (("han", "STSong-Light"), ("kana", "HeiseiMin-W3"), ("hangul", "HYSMyeongJo-Medium")):
    try:
        pdfmetrics.registerFont(UnicodeCIDFont(_cid))
        _FONT_MAP[_key] = (_cid, _cid)
    except Exception as e:
        print(f"Missing CID font {_cid}: {e}")

# Unicode ranges -> script key
_RANGES = [

    (0x0600, 0x06FF, "arabic"), (0x0750, 0x077F, "arabic"),
    (0x08A0, 0x08FF, "arabic"), (0xFB50, 0xFDFF, "arabic"), (0xFE70, 0xFEFF, "arabic"),
    (0x0900, 0x097F, "devanagari"),
    (0x0980, 0x09FF, "bengali"),
    (0x0A00, 0x0A7F, "gurmukhi"),
    (0x0A80, 0x0AFF, "gujarati"),

    (0x0B80, 0x0BFF, "tamil"),
    (0x0C00, 0x0C7F, "telugu"),
    (0x0C80, 0x0CFF, "kannada"),
    (0x0D00, 0x0D7F, "malayalam"),


    (0x1100, 0x11FF, "hangul"), (0x3130, 0x318F, "hangul"), (0xAC00, 0xD7AF, "hangul"),
    (0x3040, 0x30FF, "kana"),
    (0x3400, 0x4DBF, "han"), (0x4E00, 0x9FFF, "han"),
    (0x3000, 0x303F, "han"), (0xFF00, 0xFFEF, "han"),
]

_RTL_SCRIPTS = {"arabic", "hebrew"}


def _script_of(ch: str):
    """Script key for a character, or None for neutral chars (space/punctuation)."""
    cp = ord(ch)
    for lo, hi, key in _RANGES:
        if lo <= cp <= hi:
            return key
    if ch.isalnum():
        return "base"
    return None


def _has_rtl(text: str) -> bool:
    return any(_script_of(ch) in _RTL_SCRIPTS for ch in text)


def _fix_rtl(text: str) -> str:
    """Reshape Arabic and reorder RTL text visually (only if libs are installed)."""
    if not (RTL_FIXUP and _HAS_RTL_LIBS and _has_rtl(text)):
        return text
    try:
        return get_display(arabic_reshaper.reshape(text))
    except Exception:
        return text


def rich_text(value, bold: bool = False) -> str:
    """Escape text and wrap each script run in the matching <font> tag."""
    value = "-" if value in (None, "") else value
    text = _fix_rtl(str(value))

    runs = []  # [script_key, text]
    current = None
    for ch in text:
        key = _script_of(ch)
        if key is None:  # neutral: stay with the current run
            key = current or "base"
        if runs and runs[-1][0] == key:
            runs[-1][1] += ch
        else:
            runs.append([key, ch])
        current = key

    out = []
    for key, chunk in runs:
        escaped = escape(chunk)
        fonts = _FONT_MAP.get(key)
        if key == "base" or not fonts:
            out.append(escaped)  # use the paragraph's own font
        else:
            out.append(f'<font name="{fonts[1] if bold else fonts[0]}">{escaped}</font>')
    return "".join(out)


# ----------------------------------------------------------------
# PDF generation
# ----------------------------------------------------------------

def generate_order_pdf(recipients, order: dict, shop: dict = None) -> str:
    """Generate a clean, monochrome, multi-page order PDF and return its path."""
    shop = shop or {}

    fd, pdf_path = tempfile.mkstemp(suffix=".pdf", prefix="lala_order_")
    os.close(fd)

    page_width, page_height = A4
    content_width = 550  # total printable width in points
    side_margin = (page_width - content_width) / 2  # keeps the 550 pt block centred
    black = colors.black
    gray = colors.HexColor("#444444")
    line_color = colors.HexColor("#777777")

    def safe_text(value, bold=False):
        return rich_text(value, bold=bold)

    def money(value):
        return f"₹ {_safe_float(value):,.2f}"

    subtotal = _safe_float(order.get("subtotal"))
    delivery_fee = _safe_float(order.get("fee"))
    grand_total = subtotal + delivery_fee

    # Delivery speed + per-item breakdown (None / "" when it can't be worked out)
    delivery_speed = _delivery_speed(order)
    delivery_note = _delivery_note(order)

    order_id = order.get("orderId") or "N/A"
    order_status = order.get("status") or "New Order"
    buyer_name = order.get("buyer") or "Customer"
    buyer_mobile = str(order.get("mobile") or "")
    address = str(order.get("address") or "")
    landmark = str(order.get("landmark") or "")

    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name="LalaSection",
        parent=styles["Normal"],
        fontName="NotoSans-Bold",
        fontSize=10,
        leading=13,
        textColor=black,
        spaceBefore=5,
        spaceAfter=5,
    ))
    styles.add(ParagraphStyle(
        name="LalaLabel",
        parent=styles["Normal"],
        fontName="NotoSans-Bold",
        fontSize=8,
        leading=10,
        textColor=black,
    ))
    styles.add(ParagraphStyle(
        name="LalaBody",
        parent=styles["Normal"],
        fontName="NotoSans",
        fontSize=8.5,
        leading=11,
        textColor=black,
        wordWrap="CJK",
    ))
    styles.add(ParagraphStyle(
        name="LalaBodyRight",
        parent=styles["LalaBody"],
        alignment=TA_RIGHT,
    ))
    styles.add(ParagraphStyle(
        name="LalaTableHeader",
        parent=styles["Normal"],
        fontName="NotoSans-Bold",
        fontSize=8,
        leading=10,
        textColor=black,
        alignment=1,
    ))
    styles.add(ParagraphStyle(
        name="LalaTotal",
        parent=styles["Normal"],
        fontName="NotoSans-Bold",
        fontSize=9,
        leading=12,
        textColor=black,
        alignment=TA_RIGHT,
    ))
    styles.add(ParagraphStyle(
        name="LalaProductBody",
        parent=styles["LalaBody"],
        fontSize=6.8,
        leading=8,
        wordWrap="CJK",
    ))
    styles.add(ParagraphStyle(
        name="LalaProductHeader",
        parent=styles["LalaTableHeader"],
        fontSize=6.5,
        leading=7.5,
        wordWrap="CJK",
    ))

    # Styles used by the invoice-style layout.
    styles.add(ParagraphStyle(name="InvTitle", parent=styles["Normal"], fontName="NotoSans-Bold",
                              fontSize=15, leading=18, alignment=1, textColor=black))
    styles.add(ParagraphStyle(name="InvCompany", parent=styles["Normal"], fontName="NotoSans-Bold",
                              fontSize=13, leading=16, alignment=1, textColor=black))
    styles.add(ParagraphStyle(name="InvBillTitle", parent=styles["Normal"], fontName="NotoSans-Bold",
                              fontSize=11, leading=13, textColor=black))
    styles.add(ParagraphStyle(name="InvCenter", parent=styles["LalaBody"], alignment=1))
    styles.add(ParagraphStyle(name="InvCenterBold", parent=styles["Normal"], fontName="NotoSans-Bold",
                              fontSize=8.5, leading=11, alignment=1, textColor=black))
    styles.add(ParagraphStyle(name="InvHead", parent=styles["Normal"], fontName="NotoSans-Bold",
                              fontSize=9, leading=11, alignment=1, textColor=black))
    styles.add(ParagraphStyle(name="InvBold", parent=styles["Normal"], fontName="NotoSans-Bold",
                              fontSize=8.5, leading=11, textColor=black))
    styles.add(ParagraphStyle(name="InvLabelRight", parent=styles["InvBold"], alignment=TA_RIGHT))
    styles.add(ParagraphStyle(name="InvSign", parent=styles["Normal"], fontName="NotoSans-Bold",
                              fontSize=10, leading=12, alignment=TA_RIGHT, textColor=black))
    # Small grey line under the delivery fee label (speed + per-item breakdown)
    styles.add(ParagraphStyle(name="InvNoteRight", parent=styles["LalaBody"], alignment=TA_RIGHT,
                              fontSize=7.5, leading=9, textColor=gray))

    doc = SimpleDocTemplate(
        pdf_path,
        pagesize=A4,
        rightMargin=side_margin,
        leftMargin=side_margin,
        topMargin=15 * mm,
        bottomMargin=22 * mm,
        title=f"Lala Store Order {order_id}",
        author="Lala Store",
    )

    story = []

    # ---- Invoice-style header blocks (all stacked at the same 550 pt width) ----
    def boxed(rows, col_widths, extra_style=None, row_heights=None):
        table = Table(rows, colWidths=col_widths, rowHeights=row_heights)
        table.setStyle(TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.8, black),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ] + (extra_style or [])))
        return table

    # Determine heading based on recipient role
    recipient_roles = {
        recipient.get("role")
        for recipient in recipients
        if isinstance(recipient, dict)
    }

    if recipient_roles == {"seller"}:
        order_heading = "SALES ORDER"
    elif recipient_roles == {"buyer"}:
        order_heading = "PURCHASE ORDER"
    else:
        os.remove(pdf_path)
        return None

    story.append(boxed(
        [[Paragraph(order_heading, styles["InvTitle"])]],
        [content_width],
        [
            ("TOPPADDING", (0, 0), (-1, -1), 10),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
        ],
    ))

    seller_company_name = (
        shop.get("shop")
        or shop.get("companyName")
        or "Seller"
    )

    seller_city = str(shop.get("city") or "").strip()
    seller_pincode = str(shop.get("pincode") or "").strip()
    seller_mobile = str(shop.get("mobile") or "").strip()

    seller_location = " - ".join(
        value for value in [seller_city, seller_pincode] if value
    )

    seller_header = [
        Paragraph(safe_text(seller_company_name, bold=True), styles["InvCompany"])
    ]

    if seller_location:
        seller_header.append(
            Paragraph(safe_text(seller_location), styles["InvCenter"])
        )

    if seller_mobile:
        seller_header.append(
            Paragraph(
                f"Mobile: {safe_text(seller_mobile)}",
                styles["InvCenter"]
            )
        )

    story.append(boxed(
        [[seller_header]],
        [content_width],
        [
            ("TOPPADDING", (0, 0), (-1, -1), 10),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
        ],
    ))

    bill_cell = [
        Paragraph("Bill To", styles["InvBillTitle"]),
        Paragraph(safe_text(buyer_name), styles["LalaBody"]),
        Paragraph(safe_text(buyer_mobile), styles["LalaBody"]),
        Paragraph(f"<b>Address:</b> {safe_text(address)}", styles["LalaBody"]),
    ]
    if landmark:
        bill_cell.append(Paragraph(f"<b>Landmark:</b> {safe_text(landmark)}", styles["LalaBody"]))

    # Order ID / Order Status, plus Delivery Speed when it is known
    bill_row = [
        bill_cell,
        [Paragraph("Order ID", styles["InvCenterBold"]),
         Paragraph(safe_text(order_id), styles["InvCenter"])],
        [Paragraph("Order Status", styles["InvCenterBold"]),
         Paragraph(safe_text(order_status), styles["InvCenter"])],
    ]
    bill_widths = [210, 155, 185]
    bill_style = [
        ("VALIGN", (0, 0), (0, 0), "TOP"),
        ("LINEBEFORE", (1, 0), (2, 0), 0.8, black),
    ]

    if delivery_speed:
        bill_row.append([
            Paragraph("Delivery Speed", styles["InvCenterBold"]),
            Paragraph(safe_text(delivery_speed[1]), styles["InvCenter"]),
        ])
        bill_widths = [190, 115, 115, 130]
        bill_style = [
            ("VALIGN", (0, 0), (0, 0), "TOP"),
            ("LINEBEFORE", (1, 0), (3, 0), 0.8, black),
        ]

    story.append(boxed([bill_row], bill_widths, bill_style))

    # Product table with the order-line fields plus the available product-master
    # information.

    def product_value(value):
        """Convert product values into readable PDF text."""
        if value is None or value == "":
            return "-"
        if isinstance(value, bool):
            return "Yes" if value else "No"
        if isinstance(value, (list, tuple, dict)):
            if not value:
                return "-"
            return json.dumps(value, ensure_ascii=False, default=str)
        return str(value)

    product_detail_fields = [
        # ("name", "Product Name"),
        # ("price", "Price"),
        # ("stock", "Stock"),
        # ("mrp", "MRP"),
        # ("offer", "Offer"),
        # ("category", "Category"),
        # ("description", "Description"),
        # ("image", "Image"),
        # ("images", "Images"),
        # ("specs", "Specs"),
        # ("status", "Status"),
        # ("productCode", "Product Code"),
        # ("hsn", "HSN"),
        # ("barcode", "Barcode"),
        # ("unit", "Unit"),
        # ("taxFlow", "Tax Flow"),
        # ("productFlow", "Product Flow"),
        # ("purchasePrice", "Purchase Price"),
        # ("sellingPrice", "Selling Price"),
        # ("taxAmount", "Tax Amount"),
        # ("gst", "GST %"),
        # ("gstAmount", "GST Amount"),
        # ("cgst", "CGST %"),
        # ("cgstAmount", "CGST Amount"),
        # ("sgst", "SGST %"),
        # ("sgstAmount", "SGST Amount"),
        # ("igst", "IGST %"),
        # ("igstAmount", "IGST Amount"),
        # ("vat", "VAT %"),
        # ("vatAmount", "VAT Amount"),
        # ("variants", "Variants"),
        # ("hasVariants", "Has Variants"),
    ]

    # Cache product lookups so the same product is not queried more than once
    # while building the PDF.
    product_cache = {}

    def normalize_product_fields(data):
        """Accept both API camelCase keys and Mongo/model snake_case keys."""
        if not isinstance(data, dict):
            return {}

        normalized = dict(data)
        aliases = {
            "product_code": "productCode",
            "purchase_price": "purchasePrice",
            "selling_price": "sellingPrice",
            "tax_amount": "taxAmount",
            "tax_flow": "taxFlow",
            "product_flow": "productFlow",
            "gst_amount": "gstAmount",
            "cgst_amount": "cgstAmount",
            "sgst_amount": "sgstAmount",
            "igst_amount": "igstAmount",
            "vat_amount": "vatAmount",
            "has_variants": "hasVariants",
            "offer_type": "offerType",
            "offer_amount": "offerAmount",
        }
        for old_key, new_key in aliases.items():
            if normalized.get(new_key) in (None, "") and normalized.get(old_key) not in (None, ""):
                normalized[new_key] = normalized[old_key]
        return normalized

    def get_product_master(item):
        """Load the full product using order-line productId, then merge snapshots.

        The order document currently stores only productId/name/price/qty. The
        product's HSN, unit, offer, tax rates and other fields live in
        LalaStoreProduct, so fetch that record here for PDF generation.
        """
        if not isinstance(item, dict):
            return {}

        merged = {}
        product_id = item.get("productId") or item.get("product_id")

        if product_id:
            cache_key = str(product_id)
            if cache_key not in product_cache:
                try:
                    master = LalaStoreProduct.find_by_id(cache_key)
                    product_cache[cache_key] = normalize_product_fields(master) if isinstance(master, dict) else {}
                except Exception as lookup_error:
                    print(f"Lala Store PDF: product lookup failed for {cache_key}: {lookup_error}")
                    product_cache[cache_key] = {}
            merged.update(product_cache[cache_key])

        nested_keys = (
            "product", "productDetails", "productData", "productInfo",
            "product_info", "productSnapshot", "product_snapshot",
            "itemDetails", "itemData", "details",
        )

        # Embedded product snapshots override the live master when present.
        for key in nested_keys:
            nested = item.get(key)
            if isinstance(nested, dict):
                for field, value in normalize_product_fields(nested).items():
                    if value not in (None, ""):
                        merged[field] = value

        # Transaction-specific order-line values (price/name/qty/discount) win.
        for field, value in normalize_product_fields(item).items():
            if field not in nested_keys and value not in (None, ""):
                merged[field] = value

        return merged

    def make_product_details(item, row_index):
        product = get_product_master(item)

        detail_cells = []
        for key, label in product_detail_fields:
            value = product.get(key)
            # Do not print empty/null placeholders; show every field that has data.
            if value is not None and value != "":
                detail_cells.append((label, product_value(value)))

        if not detail_cells:
            return None

        detail_rows = []
        for start in range(0, len(detail_cells), 2):
            left_label, left_value = detail_cells[start]
            if start + 1 < len(detail_cells):
                right_label, right_value = detail_cells[start + 1]
            else:
                right_label, right_value = "", ""
            detail_rows.append([
                Paragraph(f"<b>{safe_text(left_label)}</b>", styles["LalaLabel"]),
                Paragraph(safe_text(left_value), styles["LalaBody"]),
                Paragraph(f"<b>{safe_text(right_label)}</b>" if right_label else "", styles["LalaLabel"]),
                Paragraph(safe_text(right_value) if right_label else "", styles["LalaBody"]),
            ])

        product_details_table = Table(
            detail_rows,
            colWidths=[content_width * 0.18, content_width * 0.32,
                       content_width * 0.18, content_width * 0.32],
            hAlign="LEFT",
        )
        product_details_table.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]))
        return product_details_table

    def first_value(data, keys, default=None):
        """Return the first non-empty value from a list of possible field names."""
        if not isinstance(data, dict):
            return default
        for key in keys:
            value = data.get(key)
            if value not in (None, ""):
                return value
        return default

    # Product table values come straight from the product keys (no calculation):
    #   PRICE        -> mrp
    #   DISCOUNT     -> offer   (a percentage) or offerAmount (a flat amount)
    #   TOTAL AMOUNT -> sellingPrice
    def get_line_price(product):
        return _safe_float(product.get("mrp"))

    def get_line_discount(product):
        # Offer entered as a flat amount -> show it in rupees
        if product.get("offerType") == "amount":
            amount = _safe_float(product.get("offerAmount"))
            if amount > 0:
                return money(amount)
        # Otherwise the offer is a percentage
        percent = _safe_float(str(product.get("offer") or 0).replace("%", "").strip())
        return f"{percent:g}%"

    def get_line_total(product, qty):
        return _safe_float(product.get("sellingPrice")) * qty

    # ---- Items table (invoice layout) ----
    col_w = [35, 175, 55, 60, 40, 50, 60, 75]  # total = 550
    amount_w = col_w[-1]

    item_rows = [[
        Paragraph("S No", styles["InvHead"]),
        Paragraph("Products", styles["InvHead"]),
        Paragraph("HSN", styles["InvHead"]),
        Paragraph("Price", styles["InvHead"]),
        Paragraph("Qty", styles["InvHead"]),
        Paragraph("Unit", styles["InvHead"]),
        Paragraph("Discount", styles["InvHead"]),
        Paragraph("Amount", styles["InvHead"]),
    ]]
    detail_row_indexes = []
    lines = order.get("lines") or []
    total_qty = 0.0
    total_amount = 0.0

    for index, item in enumerate(lines, start=1):
        product = get_product_master(item)
        qty = _safe_float(first_value(item, ("qty", "quantity"), 1)) or 1
        total_qty += qty
        price = get_line_price(product)
        discount_display = get_line_discount(product)
        line_total = get_line_total(product, qty)
        total_amount += line_total
        hsn = first_value(item, ("hsn", "hsnCode"), first_value(product, ("hsn", "hsnCode"), "-"))
        unit = first_value(item, ("unit", "uom"), first_value(product, ("unit", "uom"), "-"))

        item_rows.append([
            Paragraph(str(index), styles["InvCenter"]),
            Paragraph(safe_text(_line_name(item)), styles["LalaBody"]),
            Paragraph(safe_text(hsn), styles["InvCenter"]),
            Paragraph(money(price), styles["InvCenter"]),
            Paragraph(f"{qty:g}", styles["InvCenter"]),
            Paragraph(safe_text(unit), styles["InvCenter"]),
            Paragraph(safe_text(discount_display), styles["InvCenter"]),
            Paragraph(money(line_total), styles["LalaBodyRight"]),
        ])

        details = make_product_details(item, index)
        if details is not None:
            item_rows.append([details, "", "", "", "", "", "", ""])
            detail_row_indexes.append(len(item_rows) - 1)

    if not lines:
        item_rows.append([
            Paragraph("-", styles["InvCenter"]),
            Paragraph("No items found", styles["LalaBody"]),
        ] + [Paragraph("-", styles["InvCenter"])] * 6)

    # Empty filler row so the item area keeps a tall body like the invoice sample.
    row_heights = [None] * len(item_rows)
    min_body_height = 150
    item_rows.append([""] * 8)
    row_heights.append(max(6, min_body_height - 24 * max(len(lines), 1)))

    item_table_style = [
        ("BOX", (0, 0), (-1, -1), 0.8, black),
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, black),
        ("VALIGN", (0, 0), (-1, 0), "MIDDLE"),
        ("VALIGN", (0, 1), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ] + [("LINEBEFORE", (col, 0), (col, -1), 0.8, black) for col in range(1, 8)]
    for detail_row in detail_row_indexes:
        item_table_style.extend([
            ("SPAN", (0, detail_row), (-1, detail_row)),
            ("LEFTPADDING", (0, detail_row), (-1, detail_row), 8),
            ("RIGHTPADDING", (0, detail_row), (-1, detail_row), 8),
        ])
    items_table = Table(item_rows, colWidths=col_w, rowHeights=row_heights, repeatRows=1)
    items_table.setStyle(TableStyle(item_table_style))
    story.append(items_table)

    # ---- Totals row: Total Qty ........ Gross Total ----
    totals_table = Table(
        [[
            Paragraph("Total Qty", styles["InvBold"]), "", "", "",
            Paragraph(f"{total_qty:g}", styles["InvCenterBold"]),
            Paragraph("Taxable Amount", styles["InvBold"]), "",
            Paragraph(money(total_amount), styles["LalaBodyRight"]),
        ]],
        colWidths=col_w,
    )
    totals_table.setStyle(TableStyle([
        ("SPAN", (0, 0), (3, 0)),
        ("SPAN", (5, 0), (6, 0)),
        ("BOX", (0, 0), (-1, -1), 0.8, black),
        ("LINEBEFORE", (4, 0), (5, 0), 0.8, black),
        ("LINEBEFORE", (7, 0), (7, 0), 0.8, black),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))

    # ---- Payment summary: right-aligned labels, amount column under "Amount" ----
    summary_rows = []

    def add_tax_summary_for_item(item):
        product = get_product_master(item)

        def amount_value(key):
            return _safe_float(product.get(key))

        cgst_amount = amount_value("cgstAmount")
        sgst_amount = amount_value("sgstAmount")
        igst_amount = amount_value("igstAmount")
        gst_amount = amount_value("gstAmount")
        vat_amount = amount_value("vatAmount")
        generic_tax_amount = amount_value("taxAmount")

        if cgst_amount or sgst_amount:
            cgst_rate = product.get("cgst") or 0
            sgst_rate = product.get("sgst") or 0
            tax_label = f"CGST {cgst_rate}% + SGST {sgst_rate}%"
            tax_amount = cgst_amount + sgst_amount

        elif igst_amount:
            tax_label = f"IGST {product.get('igst', 0)}%"
            tax_amount = igst_amount

        elif gst_amount:
            tax_label = f"GST {product.get('gst', 0)}%"
            tax_amount = gst_amount

        elif vat_amount:
            tax_label = f"VAT {product.get('vat', 0)}%"
            tax_amount = vat_amount

        elif generic_tax_amount:
            tax_label = "Tax"
            tax_amount = generic_tax_amount

        else:
            return

        summary_rows.append([
            Paragraph(safe_text(tax_label), styles["InvLabelRight"]),
            Paragraph(money(tax_amount), styles["LalaBodyRight"]),
        ])

    for item in lines:
        if isinstance(item, dict):
            add_tax_summary_for_item(item)

    # Show payment/balance information from the order when those values exist.
    balance_fields = [
        (("paidAmount", "amountPaid", "receivedAmount", "received"), "Amount Paid"),
        (("advanceAmount", "advance", "depositAmount"), "Advance Amount"),
        (("balanceAmount", "balance", "pendingAmount", "dueAmount"), "Balance Amount"),
    ]
    for keys, label in balance_fields:
        value = first_value(order, keys, None)
        if value is not None:
            summary_rows.append([
                Paragraph(label, styles["InvLabelRight"]),
                Paragraph(money(value), styles["LalaBodyRight"]),
            ])

    # Delivery fee row: label, then a small grey line with the speed and the
    # per-item breakdown (same text as the Orders page).
    delivery_label = [Paragraph("Delivery Fee", styles["InvLabelRight"])]
    if delivery_note:
        delivery_label.append(Paragraph(safe_text(delivery_note), styles["InvNoteRight"]))

    summary_rows.extend([
        [delivery_label,
         Paragraph(money(delivery_fee), styles["LalaBodyRight"])],
        [Paragraph("Net Total", styles["InvLabelRight"]),
         Paragraph(money(grand_total), styles["LalaTotal"])],
    ])
    summary_table = Table(summary_rows, colWidths=[content_width - amount_w, amount_w])
    summary_table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.8, black),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))

    closing = [totals_table]

    payment_type = first_value(
        order, ("paymentType", "paymentMethod", "paymentMode", "payment_type"), None
    )
    if payment_type is not None:
        closing.append(boxed(
            [[Paragraph(
                f"<b>Payment Type :</b> {safe_text(payment_type)}",
                styles["LalaBody"]
            )]],
            [content_width],
        ))

    closing.append(summary_table)
    closing.append(boxed(
        [[Paragraph(
            f"<b>Amount in Words :</b> {safe_text(_amount_in_words(grand_total))}",
            styles["LalaBody"]
        )]],
        [content_width],
    ))
    story.append(KeepTogether(closing))

    # Footer text on every page (the invoice header now lives in the page body).
    def draw_page(canvas, document):
        canvas.saveState()
        canvas.setFillColor(gray)
        canvas.setFont("Helvetica", 8)
        canvas.restoreState()

    try:
        doc.build(story, onFirstPage=draw_page, onLaterPages=draw_page)
        return pdf_path
    except Exception:
        if os.path.exists(pdf_path):
            os.remove(pdf_path)
        raise