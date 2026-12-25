



import logging
from bson import ObjectId

from utils.database import mongo
from models.firebase_service import send_push

logger = logging.getLogger(__name__)

CUSTOMER_COLLECTION = "lala_store_customer"


def _get_customer_token(customer_id: str) -> str:
    """Return the saved FCM token for a customer, or '' if none/invalid id."""
    if not customer_id:
        return ""
    try:
        oid = ObjectId(customer_id)
    except Exception:
        logger.warning("[PUSH] Invalid customerId=%s", customer_id)
        return ""

    doc = mongo.db[CUSTOMER_COLLECTION].find_one(
        {"_id": oid}, {"fcmToken": 1}
    )
    token = ((doc or {}).get("fcmToken") or "").strip()
    if not token:
        logger.warning(
            "[PUSH] No fcmToken for customerId=%s (doc=%s)",
            customer_id, "found" if doc else "MISSING",
        )
    return token


def _clear_token(customer_id: str):
    """Remove a dead token so we stop sending to it."""
    try:
        oid = ObjectId(customer_id)
        mongo.db[CUSTOMER_COLLECTION].update_one(
            {"_id": oid},
            {"$unset": {"fcmToken": ""}},
        )
    except Exception:
        logger.exception("Could not clear dead FCM token for %s", customer_id)


def _push(customer_id: str, title: str, body: str, data: dict) -> bool:
    """
    Send one push to the customer's saved FCM token.
    Returns True if a notification was sent, False otherwise.
    Never raises.
    """
    try:
        token = _get_customer_token(customer_id)
        if not token:
            logger.info("No FCM token for customer %s — skipping push", customer_id)
            return False

        invalid = send_push([token], title=title, body=body, data=data)
        if invalid:
            logger.info("Dead FCM token for customer %s — clearing", customer_id)
            _clear_token(customer_id)
        return True
    except Exception:
        logger.exception("Customer push failed for %s", customer_id)
        return False

def notify_customer_order_placed(customer_id: str, order_id: str, total) -> None:
    """Customer placed an order."""
    _push(
        customer_id,
        title="Order placed ✅",
        body=f"Your order #{order_id} (₹{total}) has been received.",
        data={"type": "order_placed", "orderId": order_id},
    )


def notify_customer_order_status(customer_id: str, order_id: str, status: str) -> None:
    """Customer's order moved to a new status (Packed / Shipped / Delivered / etc.)."""
    pretty = {
        "Placed": "Order placed ✅",
        "Packed": "Order packed 📦",
        "Shipped": "Order shipped 🚚",
        "Out for delivery": "Out for delivery 🛵",
        "Delivered": "Order delivered 🎉",
    }.get(status, f"Order update: {status}")

    _push(
        customer_id,
        title=pretty,
        body=f"Order #{order_id} is now \"{status}\".",
        data={"type": "order_status", "orderId": order_id, "status": status},
    )


def notify_customer_order_cancelled(customer_id: str, order_id: str) -> None:
    """Customer's order was cancelled (by seller)."""
    _push(
        customer_id,
        title="Order cancelled ❌",
        body=f"Order #{order_id} was cancelled.",
        data={"type": "order_cancelled", "orderId": order_id},
    )

def notify_customer_login_success(customer_id: str, mobile: str) -> None:
    """
    Sent right after a successful OTP login.
    Customer gets a 'Login successful' push on their device.
    """
    _push(
        customer_id,
        title="Login successful ✅",
        body=f"You're logged in with +91 {mobile}. Welcome to Lala MyStore!",
        data={"type": "login_success", "mobile": mobile},
    )    