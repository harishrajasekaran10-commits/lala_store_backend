# M:\Lala Info Project\Lala store\lala-store-backend\utils\whatsapp_notification_service.py
import json
import logging
from pathlib import Path
import os
from dotenv import load_dotenv
import re
from urllib.request import Request, urlopen

from pymongo import ReturnDocument

from models.lala_store_order import LalaStoreOrder
from models.lalastore_shopname import LalaStoreShopName
from models.lala_store_whatsapp_automation import (
    LalaStoreWhatsAppAutomation,
)
from utils.database import mongo


# ============================================================
# ENVIRONMENT CONFIGURATION
# ============================================================

BACKEND_ENV = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(dotenv_path=BACKEND_ENV, override=False)

logger = logging.getLogger(__name__)

WHATSAPP_SERVICE_URL = os.getenv(
    "WHATSAPP_SERVICE_URL",
    "https://lalamystore.com/whatsappapi/api/whatsapp/send-message"
)


# ============================================================
# CONNECTION ID VALIDATION
# ============================================================

def validate_connection_id(connection_id):
    """
    Require an explicitly selected WhatsApp account.

    No default-account fallback is allowed for automated
    order notifications.
    """
    if not connection_id:
        raise ValueError(
            "Selected WhatsApp connection ID is required."
        )

    connection_id = str(connection_id).strip()

    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", connection_id):
        raise ValueError("Invalid WhatsApp connection ID.")

    return connection_id


# ============================================================
# PHONE NUMBER NORMALIZATION
# ============================================================

def normalize_customer_phone(phone: str) -> str:
    """Normalize an Indian mobile number to international format."""

    digits = re.sub(r"\D", "", str(phone or ""))

    if len(digits) == 10:
        digits = "91" + digits
    elif digits.startswith("0") and len(digits) == 11:
        digits = "91" + digits[1:]

    if not 8 <= len(digits) <= 15:
        raise ValueError("Invalid customer phone number")

    return digits


# ============================================================
# WHATSAPP SERVICE REQUEST
# ============================================================

def send_whatsapp_request(
    seller_id,
    phone,
    message,
    connection_id,
):
    """
    Send a message through the explicitly selected WhatsApp account.
    """

    connection_id = validate_connection_id(connection_id)

    internal_key = os.getenv("WHATSAPP_INTERNAL_API_KEY")

    if not internal_key:
        raise RuntimeError(
            "WHATSAPP_INTERNAL_API_KEY is not configured"
        )

    payload = {
        "sellerId": str(seller_id),
        "phone": normalize_customer_phone(phone),
        "message": message,
        "connectionId": connection_id,
    }

    request = Request(
        WHATSAPP_SERVICE_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-whatsapp-service-key": internal_key,
        },
        method="POST",
    )

    with urlopen(request, timeout=20) as response:
        result = json.loads(
            response.read().decode("utf-8")
        )

    if not result.get("success"):
        raise RuntimeError(
            result.get(
                "message",
                "WhatsApp message failed"
            )
        )

    return result


def get_message_id(result):
    """Support both top-level and nested message ID responses."""
    return (
        result.get("messageId")
        or (result.get("data") or {}).get("messageId")
    )


# ============================================================
# ORDER CONFIRMATION MESSAGE
# ============================================================

def build_order_confirmation_message(shop_name: str, order: dict) -> str:
    """Build a professional WhatsApp order confirmation."""

    order_id = order.get("orderId") or order.get("id", "")
    buyer = order.get("buyer") or "Customer"

    lines = order.get("lines") or []

    subtotal = float(order.get("subtotal") or 0)
    fee = float(order.get("fee") or 0)
    total = subtotal + fee

    message_lines = [
        f"Hi {buyer}! 👋",
        "",
        f"Thank you for choosing {shop_name}!",
        "",
        "🎉 Your order has been successfully placed.",
        "",
        "📦 ORDER DETAILS",
        "━━━━━━━━━━━━━━━━━━",
        f"Order ID: {order_id}",
        "",
    ]

    for index, item in enumerate(lines, start=1):
        name = item.get("name") or "Product"
        quantity = int(item.get("qty") or 0)
        price = float(item.get("price") or 0)

        message_lines.extend([
            f"{index}. {name}",
            f"   Quantity: {quantity}",
            f"   Price: Rs. {price * quantity:.2f}",
            "",
        ])

    message_lines.extend([
        "━━━━━━━━━━━━━━━━━━",
        f"Subtotal: Rs. {subtotal:.2f}",
        f"Delivery/Fee: Rs. {fee:.2f}",
        f"Total Amount: Rs. {total:.2f}",
        "",
        f"Payment Method: {order.get('paymentMethod') or 'N/A'}",
        f"Order Status: {order.get('status') or 'Placed'}",
        "",
        "We'll keep you updated as your order progresses.",
        "",
        f"Thank you for shopping with {shop_name}! ❤️",
    ])

    return "\n".join(message_lines)


# ============================================================
# SEND ORDER CONFIRMATION
# ============================================================

def send_order_confirmation(
    seller_id: str,
    order_id: str,
    connection_id: str = None,
):
    """
    Send an order confirmation through the seller's selected
    WhatsApp account using the separate Node.js service.
    """

    # Check seller preference before claiming notification.
    try:
        settings = LalaStoreWhatsAppAutomation.get_settings(seller_id)
    except Exception:
        logger.exception(
            "Could not load WhatsApp automation settings for seller: %s",
            seller_id,
        )
        return

    if not settings.get("orderConfirmation", True):
        logger.info(
            "WhatsApp order confirmation disabled for seller: %s",
            seller_id,
        )
        return

    claim_filter = {
        "orderId": order_id,
        "sellerId": seller_id,
        "whatsappOrderConfirmation.status": {
            "$nin": ["SENDING", "SENT"]
        },
    }

    # Claim notification atomically to avoid duplicate sends.
    claimed_order = mongo.db.lala_store_order.find_one_and_update(
        claim_filter,
        {
            "$set": {
                "whatsappOrderConfirmation.status": "SENDING"
            }
        },
        return_document=ReturnDocument.AFTER,
    )

    if not claimed_order:
        logger.info(
            "WhatsApp confirmation already claimed or sent: %s",
            order_id,
        )
        return

    try:
        # Validate after claiming so missing/invalid selection
        # is recorded as FAILED instead of silently skipped.
        connection_id = validate_connection_id(connection_id)

        order = LalaStoreOrder.find_by_id(order_id)

        if not order:
            raise ValueError(f"Order not found: {order_id}")

        shop = LalaStoreShopName.find_by_id(seller_id)

        shop_name = (
            shop.get("shop") if shop else None
        ) or "Your Store"

        phone = normalize_customer_phone(order.get("mobile"))

        message = build_order_confirmation_message(
            shop_name,
            order,
        )

        result = send_whatsapp_request(
            seller_id=seller_id,
            phone=phone,
            message=message,
            connection_id=connection_id,
        )

        mongo.db.lala_store_order.update_one(
            {"orderId": order_id, "sellerId": seller_id},
            {
                "$set": {
                    "whatsappOrderConfirmation.status": "SENT",
                    "whatsappOrderConfirmation.messageId": (
                        get_message_id(result)
                    ),
                    "whatsappOrderConfirmation.connectionId": connection_id,
                }
            },
        )

        logger.info(
            "WhatsApp order confirmation sent: order=%s connection=%s",
            order_id,
            connection_id,
        )

    except Exception:
        logger.exception(
            "WhatsApp order confirmation failed: %s",
            order_id,
        )

        mongo.db.lala_store_order.update_one(
            {"orderId": order_id, "sellerId": seller_id},
            {
                "$set": {
                    "whatsappOrderConfirmation.status": "FAILED"
                }
            },
        )


# ============================================================
# ORDER STATUS MESSAGE CONTENT
# ============================================================

def get_status_message_closing(status: str) -> str:
    closings = {
        "Packed": (
            "We'll notify you once your order has been shipped.\n\n"
            "Thank you for choosing our store! ❤️"
        ),
        "Shipped": (
            "We'll keep you updated on your order's journey.\n\n"
            "Thank you for shopping with us! ❤️"
        ),
        "Out for delivery": (
            "Please keep your phone available to receive your package.\n\n"
            "We hope you enjoy your purchase! ❤️"
        ),
        "Delivered": (
            "We hope you love your purchase!\n\n"
            "Thank you for shopping with us. "
            "We look forward to serving you again! ❤️"
        ),
        "Cancelled": (
            "If you need any assistance, please contact our store.\n\n"
            "We hope to serve you again! ❤️"
        ),
    }

    return closings.get(
        status,
        "Thank you for shopping with us! ❤️"
    )


# ============================================================
# SEND ORDER STATUS UPDATE
# ============================================================

def send_order_status_update(
    seller_id: str,
    order_id: str,
    status: str,
    connection_id: str = None,
):
    """
    Send an order-status update through the seller's
    explicitly selected QR-based WhatsApp account.
    """

    status_messages = {
        "Packed": "Great news! Your order has been packed. 📦",
        "Shipped": "Your order is on its way! 🚚",
        "Out for delivery": "Your order is out for delivery. 🛵",
        "Delivered": "Your order has been successfully delivered! 🎉",
        "Cancelled": "Your order has been cancelled. ❌",
    }

    message_text = status_messages.get(status)

    if not message_text:
        logger.info(
            "No WhatsApp status message configured for: %s",
            status,
        )
        return

    status_keys = {
        "Packed": "packed",
        "Shipped": "shipped",
        "Out for delivery": "out_for_delivery",
        "Delivered": "delivered",
        "Cancelled": "cancelled",
    }

    status_key = status_keys[status]

    # Frontend preference uses camelCase for outForDelivery,
    # while order notification tracking uses snake_case.
    preference_keys = {
        "Packed": "packed",
        "Shipped": "shipped",
        "Out for delivery": "outForDelivery",
        "Delivered": "delivered",
        "Cancelled": "cancelled",
    }

    preference_key = preference_keys[status]

    # Check seller preference before claiming notification.
    try:
        settings = LalaStoreWhatsAppAutomation.get_settings(seller_id)
    except Exception:
        logger.exception(
            "Could not load WhatsApp automation settings for seller: %s",
            seller_id,
        )
        return

    if not settings.get("statusUpdates", {}).get(preference_key, True):
        logger.info(
            "WhatsApp status notification disabled: seller=%s, status=%s",
            seller_id,
            status,
        )
        return

    notification_path = (
        f"whatsappOrderStatus.{status_key}.status"
    )

    # Claim notification atomically to prevent duplicates.
    claimed_order = mongo.db.lala_store_order.find_one_and_update(
        {
            "orderId": order_id,
            "sellerId": seller_id,
            notification_path: {
                "$nin": ["SENDING", "SENT"]
            },
        },
        {
            "$set": {
                notification_path: "SENDING"
            }
        },
        return_document=ReturnDocument.AFTER,
    )

    if not claimed_order:
        logger.info(
            "WhatsApp status notification already claimed or sent: %s (%s)",
            order_id,
            status,
        )
        return

    try:
        # Validate after claiming so invalid selection is recorded as FAILED.
        connection_id = validate_connection_id(connection_id)

        order = LalaStoreOrder.find_by_id(order_id)

        if not order:
            raise ValueError(f"Order not found: {order_id}")

        shop = LalaStoreShopName.find_by_id(seller_id)

        shop_name = (
            shop.get("shop") if shop else None
        ) or "Your Store"

        buyer = order.get("buyer") or "Customer"

        phone = normalize_customer_phone(
            order.get("mobile")
        )

        closing_message = get_status_message_closing(status)

        message = (
            f"Hi {buyer},\n\n"
            f"{message_text}\n\n"
            f"Store: {shop_name}\n"
            f"Order ID: {order_id}\n\n"
            f"{closing_message}"
        )

        result = send_whatsapp_request(
            seller_id=seller_id,
            phone=phone,
            message=message,
            connection_id=connection_id,
        )

        mongo.db.lala_store_order.update_one(
            {"orderId": order_id, "sellerId": seller_id},
            {
                "$set": {
                    f"whatsappOrderStatus.{status_key}.status": "SENT",
                    f"whatsappOrderStatus.{status_key}.messageId": (
                        get_message_id(result)
                    ),
                    f"whatsappOrderStatus.{status_key}.connectionId": (
                        connection_id
                    ),
                }
            },
        )

        logger.info(
            "WhatsApp status notification sent: order=%s status=%s connection=%s",
            order_id,
            status,
            connection_id,
        )

    except Exception:
        logger.exception(
            "WhatsApp status notification failed: %s (%s)",
            order_id,
            status,
        )

        mongo.db.lala_store_order.update_one(
            {"orderId": order_id, "sellerId": seller_id},
            {
                "$set": {
                    notification_path: "FAILED"
                }
            },
        )
