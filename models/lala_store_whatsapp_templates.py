# M:\Lala Info Project\Lala store\lala-store-backend\models\lala_store_whatsapp_templates.py
from datetime import datetime, timezone

from utils.database import mongo


class LalaStoreWhatsAppTemplates:

    COLLECTION = "lala_store_whatsapp_message_templates"

    DEFAULT_TEMPLATES = {
        "orderConfirmation": (
            "Hi {customer_name}! 👋\n\n"
            "Thank you for choosing {shop_name}!\n\n"
            "🎉 Your order has been successfully placed.\n\n"
            "📦 ORDER DETAILS\n"
            "Order ID: {order_id}\n"
            "Total Amount: Rs. {total_amount}\n"
            "Payment Method: {payment_method}\n\n"
            "We'll keep you updated as your order progresses.\n\n"
            "Thank you for shopping with {shop_name}! ❤️"
        ),
        "packed": (
            "Hi {customer_name},\n\n"
            "Great news! Your order has been packed. 📦\n\n"
            "Store: {shop_name}\n"
            "Order ID: {order_id}\n\n"
            "We'll notify you once your order has been shipped.\n\n"
            "Thank you for choosing our store! ❤️"
        ),
        "shipped": (
            "Hi {customer_name},\n\n"
            "Your order is on its way! 🚚\n\n"
            "Store: {shop_name}\n"
            "Order ID: {order_id}\n\n"
            "We'll keep you updated on your order's journey.\n\n"
            "Thank you for shopping with us! ❤️"
        ),
        "outForDelivery": (
            "Hi {customer_name},\n\n"
            "Your order is out for delivery. 🛵\n\n"
            "Store: {shop_name}\n"
            "Order ID: {order_id}\n\n"
            "Please keep your phone available to receive your package.\n\n"
            "Thank you for shopping with us! ❤️"
        ),
        "delivered": (
            "Hi {customer_name},\n\n"
            "Your order has been successfully delivered! 🎉\n\n"
            "Store: {shop_name}\n"
            "Order ID: {order_id}\n\n"
            "We hope you love your purchase!\n\n"
            "Thank you for shopping with us. ❤️"
        ),
        "cancelled": (
            "Hi {customer_name},\n\n"
            "Your order has been cancelled. ❌\n\n"
            "Store: {shop_name}\n"
            "Order ID: {order_id}\n\n"
            "If you need assistance, please contact our store.\n\n"
            "Thank you."
        ),
    }

    @classmethod
    def get_templates(cls, seller_id: str) -> dict:
        document = mongo.db[cls.COLLECTION].find_one(
            {"sellerId": seller_id}
        )

        templates = cls.DEFAULT_TEMPLATES.copy()

        if document:
            saved_templates = document.get("templates", {})
            templates.update({
                key: value
                for key, value in saved_templates.items()
                if key in cls.DEFAULT_TEMPLATES
                and isinstance(value, str)
            })

        return templates

    @classmethod
    def update_templates(
        cls,
        seller_id: str,
        payload: dict
    ) -> dict:

        if not isinstance(payload, dict):
            raise ValueError("Templates must be provided as an object")

        allowed_keys = set(cls.DEFAULT_TEMPLATES.keys())
        updates = {}

        for key, value in payload.items():
            if key not in allowed_keys:
                raise ValueError(f"Invalid template: {key}")

            if not isinstance(value, str):
                raise ValueError(f"Template '{key}' must be text")

            if not value.strip():
                raise ValueError(f"Template '{key}' cannot be empty")

            if len(value) > 5000:
                raise ValueError(f"Template '{key}' is too long")

            updates[key] = value

        if not updates:
            raise ValueError("No template changes provided")

        mongo.db[cls.COLLECTION].update_one(
            {"sellerId": seller_id},
            {
                "$set": {
                    **{
                        f"templates.{key}": value
                        for key, value in updates.items()
                    },
                    "updatedAt": datetime.now(timezone.utc),
                },
                "$setOnInsert": {
                    "sellerId": seller_id,
                    "createdAt": datetime.now(timezone.utc),
                },
            },
            upsert=True,
        )

        return cls.get_templates(seller_id)
