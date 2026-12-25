import re
import hashlib
import secrets
from datetime import datetime, timezone, timedelta

from utils.database import mongo
from models.lala_store_customer import LalaStoreCustomer

SESSION_DAYS = 30


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _aware(dt):
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


class LalaStoreCustomerSession:
    _indexes_ready = False

    @staticmethod
    def ensure_indexes():
        if LalaStoreCustomerSession._indexes_ready:
            return
        col = mongo.db.lala_store_customer_session
        col.create_index("tokenHash", unique=True)
        col.create_index("expiresAt", expireAfterSeconds=0)  # Mongo deletes expired sessions
        LalaStoreCustomerSession._indexes_ready = True

    @staticmethod
    def create(mobile: str) -> dict:
        """Returns {token, mobile, customerId}. Only the hash of the token is stored."""
        LalaStoreCustomerSession.ensure_indexes()
        customer_id = str(LalaStoreCustomer.oid_from_mobile(mobile))
        token = secrets.token_urlsafe(32)
        now = datetime.now(timezone.utc)
        mongo.db.lala_store_customer_session.insert_one({
            "tokenHash": _hash(token),
            "mobile": mobile,
            "customerId": customer_id,
            "CreateAt": now,
            "expiresAt": now + timedelta(days=SESSION_DAYS),
        })
        # Save this login in the customer record (shown in the seller dashboard Customers page)
        LalaStoreCustomer.touch_login(mobile)
        return {"token": token, "mobile": mobile, "customerId": customer_id}

    @staticmethod
    def find(token: str):
        if not token:
            return None
        doc = mongo.db.lala_store_customer_session.find_one({"tokenHash": _hash(token)})
        if not doc:
            return None
        exp = _aware(doc.get("expiresAt"))
        if exp and exp < datetime.now(timezone.utc):
            return None
        return {"mobile": doc["mobile"], "customerId": doc["customerId"]}

    @staticmethod
    def delete(token: str):
        if token:
            mongo.db.lala_store_customer_session.delete_one({"tokenHash": _hash(token)})

    @staticmethod
    def delete_all(customer_id: str):
        """Remove every session of this customer (all browsers / devices)."""
        if customer_id:
            mongo.db.lala_store_customer_session.delete_many({"customerId": customer_id})


class LalaStoreCustomerCart:
    """One saved cart per customer (customerId = hash of the mobile number)."""

    @staticmethod
    def _clean(lines) -> list:
        # We use a unique key combining productId and variantId so different variants don't overwrite each other
        out = {}
        for l in lines or []:
            if not l: continue

            pid = str(l.get("productId") or "").strip()
            # Extract the new variant details
            vid = str(l.get("variantId") or "").strip()
            attrs = l.get("attributes")

            try:
                qty = int(l.get("qty", 0))
            except (TypeError, ValueError):
                continue

            if pid and 0 < qty <= 999:
                # Create a unique key for this specific variant of the product
                key = f"{pid}::{vid}"

                # Save the full structured object
                out[key] = {
                    "productId": pid,
                    "variantId": vid if vid else None,
                    "attributes": attrs if attrs else None,
                    "qty": qty
                }

        return list(out.values())

    @staticmethod
    def get(customer_id: str) -> list:
        doc = mongo.db.lala_store_customer_cart.find_one({"_id": customer_id})
        return doc.get("lines", []) if doc else []

    @staticmethod
    def set(customer_id: str, lines, mobile: str = None) -> list:
        clean = LalaStoreCustomerCart._clean(lines)
        col = mongo.db.lala_store_customer_cart

        # Abandoned-cart WhatsApp reminders: a product is reminded once, but if the
        # customer removes it (or buys it) and adds it again, it can be reminded again.
        in_cart = {l["productId"] for l in clean}
        old = col.find_one({"_id": customer_id}, {"remindedProducts": 1}) or {}
        reminded = [p for p in (old.get("remindedProducts") or []) if p in in_cart]

        fields = {
            "lines": clean,
            "UpdateAt": datetime.now(timezone.utc),
            "remindedProducts": reminded,
        }
        if mobile:
            # Kept on the cart so reminders still reach the customer after logout
            fields["mobile"] = mobile

        col.update_one(
            {"_id": customer_id},
            {"$set": fields},
            upsert=True,
        )
        return clean