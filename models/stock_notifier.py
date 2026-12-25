import logging
from datetime import datetime, timezone
from bson import ObjectId
from bson.errors import InvalidId
from pymongo.errors import DuplicateKeyError
from utils.database import mongo
from models.firebase_service import send_push
from utils.product_images import image_urls

logger = logging.getLogger(__name__)

STOCK_COLLECTION = "lala_store_stock_notifications"
CUSTOMER_COLLECTION = "lala_store_customer"
PRODUCT_COLLECTION = "lala_store_product"


def _customer_variants(customer_id) -> list:
    """customer_id may be stored as a string or an ObjectId."""
    variants = [str(customer_id)]
    if ObjectId.is_valid(str(customer_id)):
        variants.append(ObjectId(str(customer_id)))
    return variants


class StockNotifier:

    # SUBSCRIBE (Notify Me)

    @staticmethod
    def subscribe(product_id: str, customer_id: str) -> dict:
        if not product_id or not customer_id:
            return {"success": False, "message": "product_id and customer_id required"}

        try:
            existing = mongo.db[STOCK_COLLECTION].find_one({
                "product_id": product_id,
                "customer_id": customer_id,
                "notification_status": "pending",
            })
            if existing:
                return {"success": True, "message": "Already subscribed", "alreadySubscribed": True}

            now = datetime.now(timezone.utc)
            mongo.db[STOCK_COLLECTION].insert_one({
                "product_id": product_id,
                "customer_id": customer_id,
                "product_stock": 0,
                "notification_status": "pending",
                "seen": False,
                "created_at": now,
            })
            return {"success": True, "message": "Subscribed successfully"}
        except Exception as e:
            logger.exception("subscribe failed")
            return {"success": False, "message": str(e)}

    # UNSUBSCRIBE (Cancel Notify / Remove from dashboard)
    # Removes pending AND notified rows. If subscription_id is given,
    # only that one row is deleted.

    @staticmethod
    def unsubscribe(product_id: str, customer_id: str, subscription_id: str = None) -> dict:
        try:
            query = {
                "customer_id": {"$in": _customer_variants(customer_id)},
                "notification_status": {"$in": ["pending", "notified"]},
            }
            # remove exactly ONE subscription if we know its id
            if subscription_id and ObjectId.is_valid(subscription_id):
                query["_id"] = ObjectId(subscription_id)
            else:
                query["product_id"] = product_id

            result = mongo.db[STOCK_COLLECTION].delete_many(query)
            if result.deleted_count:
                return {"success": True, "message": "Unsubscribed"}
            return {"success": False, "message": "Subscription not found"}
        except Exception as e:
            logger.exception("unsubscribe failed")
            return {"success": False, "message": str(e)}

    # CHECK STATUS

    @staticmethod
    def is_subscribed(product_id: str, customer_id: str) -> bool:
        return bool(mongo.db[STOCK_COLLECTION].find_one({
            "product_id": product_id,
            "customer_id": customer_id,
            "notification_status": "pending",
        }))

    # AUTO-NOTIFY (called from product update)

    @staticmethod
    def check_and_notify(product_id: str, new_stock: int, product_name: str) -> int:
        """
        Call after updating product stock in DB.
        If new_stock > 0, notify all pending subscribers via FCM.
        Returns the number of notifications sent.
        """
        if new_stock <= 0 or not product_id:
            return 0

        pending = list(mongo.db[STOCK_COLLECTION].find({
            "product_id": product_id,
            "notification_status": "pending",
        }))
        if not pending:
            return 0

        customer_oids = []
        customer_strings = []
        for p in pending:
            cid = p.get("customer_id")
            if not cid:
                continue
            cid_str = str(cid)
            customer_strings.append(cid_str)
            if ObjectId.is_valid(cid_str):
                customer_oids.append(ObjectId(cid_str))

        customers = {}
        if customer_oids:
            for c in mongo.db[CUSTOMER_COLLECTION].find(
                {"_id": {"$in": customer_oids}},
                {"fcmToken": 1},
            ):
                customers[str(c["_id"])] = (c.get("fcmToken") or "").strip()
        if customer_strings:
            for c in mongo.db[CUSTOMER_COLLECTION].find(
                {"_id": {"$in": customer_strings}},
                {"fcmToken": 1},
            ):
                customers[str(c["_id"])] = (c.get("fcmToken") or "").strip()

        # Push only to customers that have a device token. Web customers
        # (no fcmToken) still get the alert inside their dashboard "Notify me" area.
        tokens = []
        token_owner = {}
        for sub in pending:
            token = customers.get(str(sub["customer_id"]), "")
            if token:
                tokens.append(token)
                token_owner[token] = sub

        invalid_set = set()
        if tokens:
            title = "Good news! 🎉"
            body = (
                f"Your product ({product_name}) is back in stock 🎉\n"
                f"The product you were waiting for is now available. Order before it sells out!"
            )
            data = {"type": "stock_alert", "productId": product_id}
            try:
                invalid_set = set(send_push(tokens, title=title, body=body, data=data) or [])
            except Exception:
                logger.exception("send_push failed (dashboard alert is still saved)")

        # clear dead device tokens
        for token in invalid_set:
            sub = token_owner.get(token)
            if not sub:
                continue
            try:
                cid = str(sub["customer_id"])
                key = ObjectId(cid) if ObjectId.is_valid(cid) else cid
                mongo.db[CUSTOMER_COLLECTION].update_one(
                    {"_id": key},
                    {"$unset": {"fcmToken": ""}},
                )
            except Exception:
                logger.exception("could not clear dead token")

        # EVERY subscriber is marked notified, so the dashboard shows the alert
        now = datetime.now(timezone.utc)
        notified_ids = [sub["_id"] for sub in pending]
        mongo.db[STOCK_COLLECTION].update_many(
            {"_id": {"$in": notified_ids}},
            {"$set": {
                "notification_status": "notified",
                "notified_at": now,
                "product_stock": new_stock,
                "seen": False,
            }},
        )

        logger.info(
            f"Stock-notifier: dashboard alert for {len(notified_ids)}, "
            f"push attempted for {len(tokens)} (product {product_id}, {product_name})"
        )
        return len(notified_ids)

    # CURRENT STOCK OF A PRODUCT DOCUMENT (variants count too)

    @staticmethod
    def _stock_of(p: dict) -> int:
        def to_int(v):
            try:
                return int(float(v or 0))
            except (TypeError, ValueError):
                return 0

        variants = p.get("variants")
        if p.get("hasVariants") and isinstance(variants, list) and variants:
            return sum(
                max(0, to_int(v.get("stock")))
                for v in variants
                if isinstance(v, dict) and v.get("status") != "Inactive"
            )
        return max(0, to_int(p.get("stock")))

    @staticmethod
    def _load_products(product_ids) -> dict:
        oids = [ObjectId(x) for x in product_ids if ObjectId.is_valid(x)]
        found = {}
        if oids:
            for p in mongo.db[PRODUCT_COLLECTION].find({"_id": {"$in": oids}}):
                found[str(p["_id"])] = p
        return found

    # LIST SUBSCRIBED PRODUCTS (for the dashboard "Notify me" area)

    @staticmethod
    def get_customer_subscriptions(customer_id: str) -> dict:
        if not customer_id:
            return {"success": False, "message": "customer_id required"}

        try:
            query = {
                "customer_id": {"$in": _customer_variants(customer_id)},
                "notification_status": {"$in": ["pending", "notified"]},
            }
            subs = list(mongo.db[STOCK_COLLECTION].find(query).sort("created_at", -1))
            if not subs:
                return {"success": True, "products": []}

            product_map = StockNotifier._load_products(
                {str(s.get("product_id", "")) for s in subs}
            )

            # SAFETY NET: if a product is back in stock but the product-update code
            # never called check_and_notify, mark it as notified now.
            restocked = False
            for pid in {
                str(s.get("product_id", ""))
                for s in subs
                if s.get("notification_status") == "pending"
            }:
                doc = product_map.get(pid)
                if not doc:
                    continue
                stock = StockNotifier._stock_of(doc)
                if stock > 0:
                    name = doc.get("name") or doc.get("product_name") or doc.get("productName") or ""
                    StockNotifier.check_and_notify(pid, stock, name)
                    restocked = True
            if restocked:
                subs = list(mongo.db[STOCK_COLLECTION].find(query).sort("created_at", -1))

            def info(pid: str) -> dict:
                p = product_map.get(pid) or {}
                # R2 URL when the image is in Cloudflare, else what MongoDB holds
                urls = image_urls(p)
                img = urls[0] if urls else ""
                return {
                    "name": p.get("name") or p.get("product_name") or p.get("productName") or "",
                    "image": img,
                }

            return {
                "success": True,
                "products": [
                    {
                        "id": str(s["_id"]),
                        "product_id": str(s.get("product_id", "")),
                        "customer_id": str(s.get("customer_id", "")),
                        "product_name": info(str(s.get("product_id", "")))["name"],
                        "product_image": info(str(s.get("product_id", "")))["image"],
                        "product_stock": s.get("product_stock", 0),
                        "notification_status": s.get("notification_status", "pending"),
                        "seen": bool(s.get("seen", False)),
                    }
                    for s in subs
                ],
            }
        except Exception as e:
            logger.exception("get_customer_subscriptions failed")
            return {"success": False, "message": str(e)}

    # MARK RESTOCK ALERTS AS SEEN (clears the badge)

    @staticmethod
    def mark_seen(customer_id: str) -> dict:
        if not customer_id:
            return {"success": False, "message": "customer_id required"}
        try:
            mongo.db[STOCK_COLLECTION].update_many(
                {
                    "customer_id": {"$in": _customer_variants(customer_id)},
                    "notification_status": "notified",
                    "seen": {"$ne": True},
                },
                {"$set": {"seen": True}},
            )
            return {"success": True}
        except Exception as e:
            logger.exception("mark_seen failed")
            return {"success": False, "message": str(e)}