# M:\Lala Info Project\Lala store\lala-store-backend\models\lala_store_whatsapp_automation.py
from datetime import datetime, timezone

from utils.database import mongo


class LalaStoreWhatsAppAutomation:

    COLLECTION = "lala_store_whatsapp_automation_settings"

    DEFAULT_SETTINGS = {
        "orderConfirmation": True,
        "statusUpdates": {
            "packed": True,
            "shipped": True,
            "outForDelivery": True,
            "delivered": True,
            "cancelled": True,
        },
    }

    @staticmethod
    def get_settings(seller_id: str):
        collection = mongo.db[
            LalaStoreWhatsAppAutomation.COLLECTION
        ]

        document = collection.find_one({
            "sellerId": str(seller_id)
        })

        if not document:
            return {
                **LalaStoreWhatsAppAutomation.DEFAULT_SETTINGS,
                "statusUpdates": dict(
                    LalaStoreWhatsAppAutomation
                    .DEFAULT_SETTINGS["statusUpdates"]
                ),
            }

        return {
            "orderConfirmation": document.get(
                "orderConfirmation", True
            ),
            "statusUpdates": {
                key: document.get(
                    "statusUpdates", {}
                ).get(key, True)
                for key in (
                    LalaStoreWhatsAppAutomation
                    .DEFAULT_SETTINGS["statusUpdates"]
                )
            },
        }

    @staticmethod
    def update_settings(seller_id: str, payload: dict):
        collection = mongo.db[
            LalaStoreWhatsAppAutomation.COLLECTION
        ]

        updates = {}

        if "orderConfirmation" in payload:
            value = payload["orderConfirmation"]

            if type(value) is not bool:
                raise ValueError(
                    "orderConfirmation must be a boolean"
                )

            updates["orderConfirmation"] = value

        if "statusUpdates" in payload:
            status_updates = payload["statusUpdates"]

            if not isinstance(status_updates, dict):
                raise ValueError(
                    "statusUpdates must be an object"
                )

            allowed_keys = (
                LalaStoreWhatsAppAutomation
                .DEFAULT_SETTINGS["statusUpdates"]
            )

            for key, value in status_updates.items():
                if key not in allowed_keys:
                    raise ValueError(
                        f"Unsupported status update: {key}"
                    )

                if type(value) is not bool:
                    raise ValueError(
                        f"{key} must be a boolean"
                    )

                updates[f"statusUpdates.{key}"] = value

        if not updates:
            raise ValueError(
                "No valid automation settings provided"
            )

        updates["updatedAt"] = datetime.now(timezone.utc)

        collection.update_one(
            {"sellerId": str(seller_id)},
            {
                "$set": updates,
                "$setOnInsert": {
                    "sellerId": str(seller_id),
                    "createdAt": datetime.now(timezone.utc),
                },
            },
            upsert=True,
        )

        return LalaStoreWhatsAppAutomation.get_settings(
            seller_id
        )
