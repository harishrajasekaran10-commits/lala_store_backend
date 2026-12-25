# utils/lala_whatsapp.py
#
# WhatsApp Cloud API sending only. PDF building lives in utils/lala_pdf.py.

import os
import re
from bson import ObjectId
from utils.database import mongo
import requests
from dotenv import load_dotenv

from models.lala_store_order import LalaStoreOrder
from utils.lalaorder_pdf import generate_order_pdf

load_dotenv()

PHONE_NUMBER_ID = os.environ.get("MY_STORE_PHONE_NUMBER_ID")
API_VERSION = os.environ.get("MY_STORE_API_VERSION", "v21.0")
ACCESS_TOKEN = os.environ.get("MY_STORE_ACCESS_TOKEN")
BUYER_TEMPLATE = os.environ.get("BUYER_TEMPLATE", "lala_buyer_temp")
SELLER_TEMPLATE = os.environ.get("SELLER_TEMPLATE", "lala_seller_temp")
TEMPLATE_LANG = os.environ.get("TEMPLATE_LANG", "en_US")


# ----------------------------------------------------------------
# Phone number helpers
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
    
def _digits(value) -> str:
    return re.sub(r"\D", "", str(value if value is not None else ""))


def to_whatsapp_number(raw, default_cc: str = "91") -> str:
    digits = _digits(raw).lstrip("0")
    if len(digits) == 10:
        digits = default_cc + digits
    return digits if len(digits) >= 11 else ""


def seller_mobile_from_shop(shop: dict) -> str:
    """Seller number from SHOP preference WhatsApp, otherwise shop mobile."""
    if not shop:
        return ""

    pref = shop.get("systemPreference") or {}
    wa = _digits(pref.get("whatsapp"))

    if wa:
        prefix = _digits(pref.get("whatsappPrefix"))
        found = to_whatsapp_number(
            prefix + wa if prefix and len(wa) <= 10 else wa
        )
        if found:
            return found

    return to_whatsapp_number(shop.get("mobile"))


def buyer_mobile_from_order(mobile) -> str:
    """Buyer number from the order."""
    return to_whatsapp_number(mobile)


# ----------------------------------------------------------------
# Text helpers
# ----------------------------------------------------------------

def _clean(text, max_len=1000) -> str:
    """Clean text used as a WhatsApp template parameter."""
    text = re.sub(r"[\r\n\t]+", ", ", str(text))
    text = re.sub(r" {2,}", " ", text).strip()
    return (text or "-")[:max_len]


def _amount(value) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value or 0)
    return str(int(number)) if number.is_integer() else f"{number:.2f}"


def _items_text(lines) -> str:
    return ", ".join(
        f"{int(_safe_float(item.get('qty', 1)) or 1)}x {_line_name(item)}"
        for item in (lines or [])
    )


# ----------------------------------------------------------------
# WhatsApp PDF sending
# recipients = [{"mobile": "...", "role": "buyer"|"seller"}]
# ----------------------------------------------------------------

def _upload_pdf_for_role(role, order, shop, pdf_filename):
    """Generate the PDF for ONE role and upload it. Returns (media_id, error)."""
    pdf_path = None
    try:
        pdf_path = generate_order_pdf([{"role": role}], order, shop)
        if not pdf_path or not os.path.exists(pdf_path):
            return None, ({"error": f"PDF generation failed for {role}"}, 500)

        media_url = f"https://graph.facebook.com/{API_VERSION}/{PHONE_NUMBER_ID}/media"
        with open(pdf_path, "rb") as pdf_file:
            media_resp = requests.post(
                media_url,
                headers={"Authorization": f"Bearer {ACCESS_TOKEN}"},
                files={"file": (pdf_filename, pdf_file, "application/pdf")},
                data={"messaging_product": "whatsapp"},
                timeout=30,
            )

        if media_resp.status_code not in (200, 201):
            print("WhatsApp media upload failed:", media_resp.text)
            return None, ({"error": "Media upload failed", "details": media_resp.text}, 500)

        media_id = media_resp.json().get("id")
        if not media_id:
            return None, ({"error": "Media ID missing", "details": media_resp.json()}, 500)

        return media_id, None
    finally:
        if pdf_path and os.path.exists(pdf_path):
            try:
                os.remove(pdf_path)
            except Exception as cleanup_error:
                print("Cleanup error:", cleanup_error)
                

# ----------------------------------------------------------------
# WhatsApp Cloud API order-status template sending
# ----------------------------------------------------------------
ORDER_STATUS_TEMPLATES = {
    "order_packed",
    "order_shipped",
    "out_of_deliver",
    "order_deliver",
    "order_cancel",
}


def whatsapp_send_order_status_template(
    mobile,
    template_name,
    customer_name,
    shop_name,
    order_id,
):
    """Send one approved Meta order-status template to the customer."""
    if template_name not in ORDER_STATUS_TEMPLATES:
        raise ValueError(f"Unsupported order-status template: {template_name}")

    if not PHONE_NUMBER_ID or not ACCESS_TOKEN:
        raise RuntimeError("WhatsApp Cloud API credentials are missing in .env")

    recipient = to_whatsapp_number(mobile)
    if not recipient:
        raise ValueError("Invalid customer WhatsApp number")

    message_url = (
        f"https://graph.facebook.com/{API_VERSION}/"
        f"{PHONE_NUMBER_ID}/messages"
    )

    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": recipient,
        "type": "template",
        "template": {
            "name": template_name,
            "language": {"code": TEMPLATE_LANG},
            "components": [
                {
                    "type": "body",
                    "parameters": [
                        {"type": "text", "text": _clean(customer_name)},
                        {"type": "text", "text": _clean(shop_name)},
                        {"type": "text", "text": _clean(order_id)},
                    ],
                }
            ],
        },
    }

    response = requests.post(
        message_url,
        headers={
            "Authorization": f"Bearer {ACCESS_TOKEN}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=30,
    )

    if response.status_code not in (200, 201):
        raise RuntimeError(
            f"Meta WhatsApp status template failed "
            f"({response.status_code}): {response.text}"
        )

    response_data = response.json()
    messages = response_data.get("messages") or []
    message_id = messages[0].get("id") if messages else None

    if not message_id:
        raise RuntimeError(
            f"Meta accepted response but returned no message ID: {response_data}"
        )

    return {
        "success": True,
        "messageId": message_id,
        "provider": "meta",
        "to": recipient,
    }


def whatsapp_send_pdf(recipients, order_id, seller_id=None):
    try:
        if not recipients or not order_id:
            return {"error": "mobiles or orderId missing"}, 400

        if not PHONE_NUMBER_ID or not ACCESS_TOKEN:
            print("WhatsApp: PHONE_NUMBER_ID / ACCESS_TOKEN missing in .env")
            return {"error": "WhatsApp env not configured"}, 500

        order = LalaStoreOrder.find_by_id(order_id)
        if not order:
            return {"error": "Order not found"}, 404

        shop = {}
        if seller_id:
            shop = mongo.db.lala_store_shop.find_one(
                {"_id": ObjectId(seller_id)}
            ) or {}

        display_id = order.get("orderId") or order_id
        buyer_name = order.get("buyer") or "Customer"
        buyer_mobile = str(order.get("mobile") or "")[-10:]
        total_amount = (
            _safe_float(order.get("subtotal"))
            + _safe_float(order.get("fee"))
        )

        address = order.get("address") or ""
        if order.get("landmark"):
            address = f"{address}, {order['landmark']}"

        items = _items_text(order.get("lines"))

        message_url = (
            f"https://graph.facebook.com/{API_VERSION}/"
            f"{PHONE_NUMBER_ID}/messages"
        )

        failed = []
        seen = set()
        media_ids = {}   # role -> (media_id, pdf_filename)

        for recipient in recipients:
            raw_mobile = recipient.get("mobile")
            role = recipient.get("role")

            if not raw_mobile or role not in ("buyer", "seller"):
                continue

            mobile = to_whatsapp_number(raw_mobile)

            if not mobile or (mobile, role) in seen:
                continue
            seen.add((mobile, role))

            # NEW: generate + upload one PDF per role
            if role not in media_ids:
                pdf_filename = f"{display_id}_{role}.pdf"
                media_id, err = _upload_pdf_for_role(role, order, shop, pdf_filename)
                if err:
                    return err
                media_ids[role] = (media_id, pdf_filename)

            media_id, pdf_filename = media_ids[role]

            if role == "seller":
                template_name = SELLER_TEMPLATE
                body_params = [
                    display_id,
                    f"{buyer_name} ({buyer_mobile})",
                    items,
                    _amount(total_amount),
                    address,
                ]
            else:
                template_name = BUYER_TEMPLATE
                body_params = [
                    display_id,
                    _amount(total_amount),
                ]

            # ===== payload: UNCHANGED =====
            payload = {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": mobile,
                "type": "template",
                "template": {
                    "name": template_name,
                    "language": {"code": TEMPLATE_LANG},
                    "components": [
                        {
                            "type": "header",
                            "parameters": [
                                {
                                    "type": "document",
                                    "document": {
                                        "id": media_id,
                                        "filename": pdf_filename,
                                    },
                                }
                            ],
                        },
                        {
                            "type": "body",
                            "parameters": [
                                {
                                    "type": "text",
                                    "text": _clean(parameter),
                                }
                                for parameter in body_params
                            ],
                        },
                    ],
                },
            }
            # ===== end payload =====

            response = requests.post(
                message_url,
                headers={
                    "Authorization": f"Bearer {ACCESS_TOKEN}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=30,
            )

            if response.status_code not in (200, 201):
                print(f"WhatsApp {role} send failed:", response.status_code, response.text)
                failed.append({
                    "role": role,
                    "mobile": mobile,
                    "status": response.status_code,
                    "response": response.text,
                })
            else:
                print(f"WhatsApp {role} accepted by Meta:", mobile, response.text)

        media_summary = {r: m[0] for r, m in media_ids.items()}

        if failed:
            return {
                "warning": "PDF sent partially",
                "media_ids": media_summary,
                "failed": failed,
            }, 207

        return {
            "message": "WhatsApp PDF sent successfully",
            "media_ids": media_summary,
        }, 200

    except Exception as error:
        print("WhatsApp API Error============", str(error))
        return {
            "error": "Internal server error",
            "details": str(error),
        }, 500