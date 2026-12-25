# M:\Lala Info Project\Lala store\lala-store-backend\utils\whatsapp_order_automation.py
import json
import logging
from pathlib import Path
import os
from dotenv import load_dotenv
import re
from urllib.request import Request, urlopen

from pymongo import ReturnDocument

from models.lala_store_order import LalaStoreOrder
from models.lala_store_whatsapp_templates import (
    LalaStoreWhatsAppTemplates,
)
from models.lalastore_shopname import LalaStoreShopName
from models.lala_store_whatsapp_automation import (
    LalaStoreWhatsAppAutomation,
)
from models.lala_store_whatsapp_notification_settings import (
    LalaStoreWhatsAppNotificationSettings,
)

from utils.database import mongo
from utils.lala_whatsapp import whatsapp_send_order_status_template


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


def get_seller_notification_connection(seller_id):
    """
    Retrieve the WhatsApp account selected by the seller
    for automatic order notifications.
    """
    settings = LalaStoreWhatsAppNotificationSettings.get_settings(
        seller_id
    )

    connection_id = settings.get("connectionId")

    if not connection_id:
        raise ValueError(
            f"No WhatsApp notification account selected for seller: {seller_id}"
        )

    return validate_connection_id(connection_id)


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
# WHATSAPP TEMPLATE RENDERING
# ============================================================

def render_whatsapp_template(template, order, shop_name):
    """
    Replace supported placeholders in a seller's saved template.
    Unknown placeholders are preserved.
    """

    total = (
        float(order.get("subtotal") or 0)
        + float(order.get("fee") or 0)
    )

    values = {
        "customer_name": order.get("buyer") or "Customer",
        "shop_name": shop_name or "Your Store",
        "order_id": (
            order.get("orderId")
            or order.get("id")
            or ""
        ),
        "total_amount": f"{total:.2f}",
        "payment_method": order.get("paymentMethod") or "N/A",
    }

    def replace_placeholder(match):
        key = match.group(1)

        if key not in values:
            return match.group(0)

        return str(values[key])

    return re.sub(
        r"\{([a-zA-Z0-9_]+)\}",
        replace_placeholder,
        template,
    )


# ============================================================
# ORDER CONFIRMATION MESSAGE
# ============================================================

def build_order_confirmation_message(shop_name: str, order: dict) -> str:
    """
    Legacy fallback message builder.

    Kept for backward compatibility. The automatic order
    confirmation now uses the seller's saved template.
    """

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
    connection_id=None
):
    """
    Send an order confirmation through the seller's selected
    WhatsApp account using the separate WhatsApp service.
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
        # Retrieve selected account when not explicitly supplied.
        if not connection_id:
            connection_id = get_seller_notification_connection(seller_id)
        else:
            connection_id = validate_connection_id(connection_id)

        order = LalaStoreOrder.find_by_id(order_id)

        if not order:
            raise ValueError(f"Order not found: {order_id}")

        shop = LalaStoreShopName.find_by_id(seller_id)

        shop_name = (
            shop.get("shop") if shop else None
        ) or "Your Store"

        phone = normalize_customer_phone(order.get("mobile"))

        # Always fetch the latest saved seller template.
        templates = LalaStoreWhatsAppTemplates.get_templates(
            seller_id
        )

        template = templates.get("orderConfirmation")

        if not isinstance(template, str) or not template.strip():
            raise ValueError(
                "Order confirmation template is missing or empty"
            )

        message = render_whatsapp_template(
            template,
            order,
            shop_name,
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
    """
    Legacy fallback closing messages.

    Kept for backward compatibility. Automatic status
    notifications now use the seller's saved templates.
    """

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
    """Send a status notification using only the seller-selected provider."""

    # MongoDB tracking keys.
    status_keys = {
        "Packed": "packed",
        "Shipped": "shipped",
        "Out for delivery": "out_for_delivery",
        "Delivered": "delivered",
        "Cancelled": "cancelled",
    }

    # Existing seller-saved QR template keys.
    template_keys = {
        "Packed": "packed",
        "Shipped": "shipped",
        "Out for delivery": "outForDelivery",
        "Delivered": "delivered",
        "Cancelled": "cancelled",
    }

    # Existing frontend automation preference keys.
    preference_keys = {
        "Packed": "packed",
        "Shipped": "shipped",
        "Out for delivery": "outForDelivery",
        "Delivered": "delivered",
        "Cancelled": "cancelled",
    }

    # Approved Meta Cloud API template names.
    meta_template_keys = {
        "Packed": "order_packed",
        "Shipped": "order_shipped",
        "Out for delivery": "out_of_deliver",
        "Delivered": "order_deliver",
        "Cancelled": "order_cancel",
    }

    if status not in status_keys:
        logger.info("No WhatsApp status notification configured for: %s", status)
        return

    status_key = status_keys[status]
    template_key = template_keys[status]
    preference_key = preference_keys[status]
    meta_template_name = meta_template_keys[status]

    # Load the seller's automation preferences.
    try:
        automation_settings = LalaStoreWhatsAppAutomation.get_settings(seller_id)
    except Exception:
        logger.exception(
            "Could not load WhatsApp automation settings for seller: %s",
            seller_id,
        )
        return

    if not automation_settings.get("statusUpdates", {}).get(preference_key, True):
        logger.info(
            "WhatsApp status notification disabled: seller=%s, status=%s",
            seller_id,
            status,
        )
        return

    # Determine the one provider selected by this seller.
    try:
        notification_settings = LalaStoreWhatsAppNotificationSettings.get_settings(
            seller_id
        )
        notification_provider = (
            notification_settings.get("notificationProvider") or "meta"
        ).strip().lower()

        if notification_provider not in ("meta", "qr"):
            raise ValueError(
                f"Unsupported WhatsApp notification provider: {notification_provider}"
            )

    except Exception:
        logger.exception(
            "Could not load WhatsApp notification provider for seller: %s",
            seller_id,
        )
        return

    notification_path = f"whatsappOrderStatus.{status_key}.status"

    # Claim notification atomically to prevent duplicate sends.
    claimed_order = mongo.db.lala_store_order.find_one_and_update(
        {
            "orderId": order_id,
            "sellerId": seller_id,
            notification_path: {"$nin": ["SENDING", "SENT"]},
        },
        {"$set": {notification_path: "SENDING"}},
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
        # QR requires the seller's explicitly selected connection.
        # Meta Cloud API does not require a QR connection ID.
        if notification_provider == "qr":
            if not connection_id:
                connection_id = notification_settings.get("connectionId")
            connection_id = validate_connection_id(connection_id)

        order = LalaStoreOrder.find_by_id(order_id)
        if not order:
            raise ValueError(f"Order not found: {order_id}")

        shop = LalaStoreShopName.find_by_id(seller_id)
        shop_name = (shop.get("shop") if shop else None) or "Your Store"
        phone = normalize_customer_phone(order.get("mobile"))
        customer_name = order.get("buyer") or "Customer"
        display_order_id = order.get("orderId") or order_id

        if notification_provider == "meta":
            # Approved Meta template: customer name, shop name, order ID.
            result = whatsapp_send_order_status_template(
                mobile=phone,
                template_name=meta_template_name,
                customer_name=customer_name,
                shop_name=shop_name,
                order_id=display_order_id,
            )
            message_id = result.get("messageId")

            mongo.db.lala_store_order.update_one(
                {"orderId": order_id, "sellerId": seller_id},
                {
                    "$set": {
                        notification_path: "SENT",
                        f"whatsappOrderStatus.{status_key}.messageId": message_id,
                        f"whatsappOrderStatus.{status_key}.provider": "meta",
                    },
                    "$unset": {
                        f"whatsappOrderStatus.{status_key}.connectionId": "",
                    },
                },
            )

            logger.info(
                "Meta WhatsApp status template sent: order=%s status=%s template=%s",
                order_id,
                status,
                meta_template_name,
            )
            return

        # QR provider: preserve the existing seller-saved text template flow.
        templates = LalaStoreWhatsAppTemplates.get_templates(seller_id)
        template = templates.get(template_key)

        if not isinstance(template, str) or not template.strip():
            raise ValueError(
                f"WhatsApp template '{template_key}' is missing or empty"
            )

        message = render_whatsapp_template(template, order, shop_name)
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
                    notification_path: "SENT",
                    f"whatsappOrderStatus.{status_key}.messageId": get_message_id(result),
                    f"whatsappOrderStatus.{status_key}.connectionId": connection_id,
                    f"whatsappOrderStatus.{status_key}.provider": "qr",
                }
            },
        )

        logger.info(
            "QR WhatsApp status notification sent: order=%s status=%s connection=%s",
            order_id,
            status,
            connection_id,
        )

    except Exception:
        logger.exception(
            "WhatsApp status notification failed: order=%s status=%s provider=%s",
            order_id,
            status,
            notification_provider,
        )

        mongo.db.lala_store_order.update_one(
            {"orderId": order_id, "sellerId": seller_id},
            {"$set": {notification_path: "FAILED"}},
        )
