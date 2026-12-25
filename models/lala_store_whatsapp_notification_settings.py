
from datetime import datetime, timezone
import re

from utils.database import mongo


class LalaStoreWhatsAppNotificationSettings:

    COLLECTION = "lala_store_whatsapp_notification_settings"

    DEFAULT_PROVIDER = "meta"

    ALLOWED_PROVIDERS = ("meta", "qr")

    CONNECTION_ID_PATTERN = re.compile(
        r"^[a-zA-Z0-9_-]{1,80}$"
    )

    @staticmethod
    def _validate_connection_id(connection_id):
        if connection_id is None:
            return None

        if not isinstance(connection_id, str):
            raise ValueError("connectionId must be a string")

        connection_id = connection_id.strip()

        if not LalaStoreWhatsAppNotificationSettings.CONNECTION_ID_PATTERN.fullmatch(
            connection_id
        ):
            raise ValueError("Invalid WhatsApp connection ID")

        return connection_id

    @staticmethod
    def _validate_provider(provider):
        if not isinstance(provider, str):
            raise ValueError(
                "notificationProvider must be a string"
            )

        provider = provider.strip().lower()

        if provider not in LalaStoreWhatsAppNotificationSettings.ALLOWED_PROVIDERS:
            raise ValueError(
                "notificationProvider must be either 'meta' or 'qr'"
            )

        return provider

    @staticmethod
    def get_settings(seller_id: str):
        collection = mongo.db[
            LalaStoreWhatsAppNotificationSettings.COLLECTION
        ]

        document = collection.find_one({
            "sellerId": str(seller_id)
        })

        if not document:
            return {
                "notificationProvider": "meta",
                "connectionId": None,
            }

        # Existing sellers without a provider field
        # automatically continue using Meta.
        return {
            "notificationProvider": document.get(
                "notificationProvider",
                "meta"
            ),
            "connectionId": document.get("connectionId"),
        }

    @staticmethod
    def update_settings(seller_id: str, payload: dict):

        if not isinstance(payload, dict):
            raise ValueError("Request body must be an object")

        if not payload:
            raise ValueError("No settings provided")

        allowed_fields = {
            "notificationProvider",
            "connectionId",
        }

        unsupported = set(payload.keys()) - allowed_fields

        if unsupported:
            raise ValueError(
                f"Unsupported settings: {', '.join(unsupported)}"
            )

        collection = mongo.db[
            LalaStoreWhatsAppNotificationSettings.COLLECTION
        ]

        seller_id = str(seller_id)

        existing = collection.find_one({
            "sellerId": seller_id
        }) or {}

        # Preserve existing values when a field is omitted.
        provider = existing.get(
            "notificationProvider",
            LalaStoreWhatsAppNotificationSettings.DEFAULT_PROVIDER,
        )

        connection_id = existing.get("connectionId")

        if "notificationProvider" in payload:
            provider = (
                LalaStoreWhatsAppNotificationSettings
                ._validate_provider(
                    payload["notificationProvider"]
                )
            )

        if "connectionId" in payload:
            connection_id = (
                LalaStoreWhatsAppNotificationSettings
                ._validate_connection_id(
                    payload["connectionId"]
                )
            )

        # QR automation must have a selected account.
        if provider == "qr" and not connection_id:
            raise ValueError(
                "Select a WhatsApp connection before enabling QR notifications"
            )

        now = datetime.now(timezone.utc)

        collection.update_one(
            {"sellerId": seller_id},
            {
                "$set": {
                    "notificationProvider": provider,
                    "connectionId": connection_id,
                    "updatedAt": now,
                },
                "$setOnInsert": {
                    "sellerId": seller_id,
                    "createdAt": now,
                },
            },
            upsert=True,
        )

        return (
            LalaStoreWhatsAppNotificationSettings
            .get_settings(seller_id)
        )

    @staticmethod
    def clear_settings(seller_id: str):

        collection = mongo.db[
            LalaStoreWhatsAppNotificationSettings.COLLECTION
        ]

        now = datetime.now(timezone.utc)

        collection.update_one(
            {"sellerId": str(seller_id)},
            {
                "$set": {
                    "notificationProvider": "meta",
                    "connectionId": None,
                    "updatedAt": now,
                },
                "$setOnInsert": {
                    "sellerId": str(seller_id),
                    "createdAt": now,
                },
            },
            upsert=True,
        )

        return (
            LalaStoreWhatsAppNotificationSettings
            .get_settings(seller_id)
        )
