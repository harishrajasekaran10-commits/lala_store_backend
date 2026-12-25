"""
LALA Store order-status WhatsApp notifications.

This module is intentionally separate from utils/lala_whatsapp.py.
It sends the five approved Meta WhatsApp message templates and does not
change the existing order-confirmation/PDF notification flow.
"""

import os
import re
from typing import Any, Dict, Tuple

import requests
from dotenv import load_dotenv

load_dotenv()

PHONE_NUMBER_ID = os.environ.get("MY_STORE_PHONE_NUMBER_ID")
API_VERSION = os.environ.get("MY_STORE_API_VERSION", "v21.0")
ACCESS_TOKEN = os.environ.get("MY_STORE_ACCESS_TOKEN")
TEMPLATE_LANG = os.environ.get("TEMPLATE_LANG", "en_US")

ORDER_STATUS_TEMPLATES = {
    "cancelled": "order_cancel",
    "packed": "order_packed",
    "shipped": "order_shipped",
    "out_for_delivery": "out_of_deliver",
    "delivered": "order_deliver",
}


def _digits(value: Any) -> str:
    return re.sub(r"\\D", "", str(value if value is not None else ""))


def to_whatsapp_number(raw: Any, default_cc: str = "91") -> str:
    """Normalize a phone number to digits with country code."""
    digits = _digits(raw).lstrip("0")
    if len(digits) == 10:
        digits = default_cc + digits
    return digits if len(digits) >= 11 else ""


def _clean_parameter(value: Any, max_len: int = 1000) -> str:
    """Normalize a dynamic value before using it as a template parameter."""
    text = re.sub(r"[\\r\\n\\t]+", " ", str(value if value is not None else ""))
    text = re.sub(r" {2,}", " ", text).strip()
    return (text or "-")[:max_len]


def send_order_status_notification(
    mobile: str,
    template_name: str,
    customer_name: str,
    shop_name: str,
    order_id: str,
) -> Tuple[Dict[str, Any], int]:
    """
    Send one approved order-status template to a customer.

    template_name must be one of:
      order_cancel, order_packed, order_shipped,
      out_of_deliver, order_deliver

    The approved body parameter order is:
      1. customer_name
      2. shop_name
      3. order_id

    Returns (result, HTTP-like status code), matching the existing
    whatsapp_send_pdf() return convention.
    """
    if not all([mobile, template_name, customer_name, shop_name, order_id]):
        return {
            "error": "mobile, template_name, customer_name, shop_name and order_id are required"
        }, 400

    allowed_templates = set(ORDER_STATUS_TEMPLATES.values())
    if template_name not in allowed_templates:
        return {
            "error": "Unsupported order-status template",
            "allowed_templates": sorted(allowed_templates),
        }, 400

    if not PHONE_NUMBER_ID or not ACCESS_TOKEN:
        return {"error": "WhatsApp PHONE_NUMBER_ID / ACCESS_TOKEN not configured"}, 500

    recipient = to_whatsapp_number(mobile)
    if not recipient:
        return {"error": "Invalid WhatsApp recipient mobile number"}, 400

    url = f"https://graph.facebook.com/{API_VERSION}/{PHONE_NUMBER_ID}/messages"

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
                        {"type": "text", "text": _clean_parameter(customer_name)},
                        {"type": "text", "text": _clean_parameter(shop_name)},
                        {"type": "text", "text": _clean_parameter(order_id)},
                    ],
                }
            ],
        },
    }

    try:
        response = requests.post(
            url,
            headers={
                "Authorization": f"Bearer {ACCESS_TOKEN}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=30,
        )

        try:
            response_data = response.json()
        except ValueError:
            response_data = {"response": response.text}

        if response.status_code not in (200, 201):
            return {
                "error": "Meta WhatsApp template message failed",
                "template": template_name,
                "recipient": recipient,
                "status": response.status_code,
                "details": response_data,
            }, response.status_code

        return {
            "message": "Order-status WhatsApp notification accepted by Meta",
            "template": template_name,
            "recipient": recipient,
            "meta_response": response_data,
        }, 200

    except requests.RequestException as error:
        return {
            "error": "Unable to connect to Meta WhatsApp Cloud API",
            "details": str(error),
        }, 502


def send_order_status_by_event(
    mobile: str,
    event: str,
    customer_name: str,
    shop_name: str,
    order_id: str,
) -> Tuple[Dict[str, Any], int]:
    """
    Convenience wrapper that selects the approved template by order event.

    Supported events: cancelled, packed, shipped, out_for_delivery, delivered.
    """
    template_name = ORDER_STATUS_TEMPLATES.get(event)
    if not template_name:
        return {
            "error": "Unsupported order-status event",
            "allowed_events": sorted(ORDER_STATUS_TEMPLATES),
        }, 400

    return send_order_status_notification(
        mobile=mobile,
        template_name=template_name,
        customer_name=customer_name,
        shop_name=shop_name,
        order_id=order_id,
    )
