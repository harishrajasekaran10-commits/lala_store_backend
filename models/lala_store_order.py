# models/lala_store_order.py
import re
import secrets
from datetime import datetime, date, timezone

import pymongo
from bson import ObjectId
from bson.errors import InvalidId
from pymongo.errors import DuplicateKeyError

from utils.database import mongo

_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_ORDER_ID_RE = re.compile(r"^LS-[A-Z0-9]{12}$")
TRACKING_RE = re.compile(r"^[A-Z0-9][A-Z0-9-]{4,29}$")   # e.g. LALA-TJ4THYN24O8N

STAGES = ["Placed", "Packed", "Shipped", "Out for delivery", "Delivered"]
NEEDS_TRACKING = ("Shipped", "Out for delivery", "Delivered")


def generate_order_id() -> str:
    """Example: LS-IQAM4TILHXQ3"""
    return "LS-" + "".join(secrets.choice(_CHARS) for _ in range(12))


def generate_tracking_id() -> str:
    """Example: LALA-TJ4THYN24O8N"""
    return "LALA-" + "".join(secrets.choice(_CHARS) for _ in range(12))


def normalize_tracking(value) -> str:
    return (value or "").strip().upper().replace(" ", "")


class LalaStoreOrder:
    _indexes_ready = False

    def __init__(
        self, seller_id: str, customer_id: str, buyer: str, address: str,
        mobile: str, landmark: str, lines: list, subtotal, fee,
        payment_method: str = "Cash on Delivery", status: str = "Placed",
        tracking_id: str = "", courier: str = "", eta: str = "", note: str = "",
        order_id: str = None,
        CreateAt: datetime = None, UpdateAt: datetime = None,
    ):
        self.order_id = order_id if order_id and _ORDER_ID_RE.match(order_id) else generate_order_id()
        self.mongo_id = None
        self.seller_id = seller_id
        self.customer_id = customer_id
        self.buyer = buyer
        self.address = address
        self.mobile = mobile
        self.landmark = landmark
        self.lines = lines
        self.subtotal = subtotal
        self.fee = fee
        self.payment_method = payment_method
        self.status = status
        self.tracking_id = tracking_id
        self.courier = courier
        self.eta = eta
        self.note = note
        self.CreateAt = CreateAt or datetime.now(timezone.utc)
        self.UpdateAt = UpdateAt or self.CreateAt

    # ------------------------------------------------------------------ #
    @staticmethod
    def ensure_indexes():
        """Unique orderId and unique (non-empty) trackingId."""
        if LalaStoreOrder._indexes_ready:
            return
        col = mongo.db.lala_store_order
        col.create_index(
            "orderId", unique=True,
            partialFilterExpression={"orderId": {"$type": "string"}},
        )
        col.create_index(
            "trackingId", unique=True,
            partialFilterExpression={"trackingId": {"$gt": ""}},  # empty "" is ignored
        )
        LalaStoreOrder._indexes_ready = True

    def json(self):
        return {
            "orderId": self.order_id,
            "sellerId": self.seller_id, "customerId": self.customer_id,
            "buyer": self.buyer, "address": self.address, "mobile": self.mobile,
            "landmark": self.landmark, "lines": self.lines, "subtotal": self.subtotal,
            "fee": self.fee, "paymentMethod": self.payment_method, "status": self.status,
            "trackingId": self.tracking_id, "courier": self.courier, "eta": self.eta,
            "note": self.note, "placedAt": self.CreateAt, "updatedAt": self.UpdateAt,
        }

    def save(self):
        LalaStoreOrder.ensure_indexes()
        for _ in range(5):
            try:
                result = mongo.db.lala_store_order.insert_one(self.json())
                self.mongo_id = str(result.inserted_id)
                return result
            except DuplicateKeyError:
                self.order_id = generate_order_id()
        raise RuntimeError("Could not generate a unique order id")

    # ------------------------------------------------------------------ #
    @staticmethod
    def _serialize(doc: dict) -> dict:
        mongo_id = str(doc["_id"])
        doc["_id"] = mongo_id
        display_id = doc.get("orderId") or mongo_id
        doc["id"] = display_id
        doc["orderId"] = display_id
        doc["lala_store_order_id"] = display_id
        for k, v in list(doc.items()):
            if isinstance(v, datetime):
                doc[k] = v.isoformat()
        return doc

    @staticmethod
    def _filter(order_id: str):
        if not order_id:
            return None
        conditions = [{"orderId": order_id}]
        try:
            conditions.append({"_id": ObjectId(order_id)})
        except (InvalidId, TypeError):
            pass
        return {"$or": conditions}

    @staticmethod
    def find_all(seller_id: str = None, customer_id: str = None):
        query = {}
        if seller_id:
            query["sellerId"] = seller_id
        if customer_id:
            query["customerId"] = customer_id
        docs = list(
            mongo.db.lala_store_order.find(
                query, sort=[("placedAt", pymongo.DESCENDING)]
            )
        )
        return [LalaStoreOrder._serialize(d) for d in docs]

    @staticmethod
    def find_by_id(order_id: str):
        flt = LalaStoreOrder._filter(order_id)
        if not flt:
            return None
        doc = mongo.db.lala_store_order.find_one(flt)
        return LalaStoreOrder._serialize(doc) if doc else None

    @staticmethod
    def find_by_tracking_id(tracking_id: str):
        tid = normalize_tracking(tracking_id)
        if not tid:
            return None
        doc = mongo.db.lala_store_order.find_one({"trackingId": tid})
        return LalaStoreOrder._serialize(doc) if doc else None

    @staticmethod
    def update_tracking(order_id: str, patch: dict) -> bool:
        """Seller tracking update AND customer cancel. Validation is done in the route."""
        flt = LalaStoreOrder._filter(order_id)
        if not flt:
            return False
        allowed = {"status", "trackingId", "courier", "eta", "note"}
        data = {k: v for k, v in patch.items() if k in allowed}
        if not data:
            return False
        data["updatedAt"] = datetime.now(timezone.utc)
        try:
            result = mongo.db.lala_store_order.update_one(flt, {"$set": data})
        except DuplicateKeyError:
            raise ValueError("This tracking ID is already used by another order")
        return result.matched_count > 0
    
    @staticmethod
    def dashboard_summary(limit: int = 8):
        """Counts, order value and the latest orders, computed inside MongoDB."""
        col = mongo.db.lala_store_order   # <-- use the SAME collection name as in this class's save()

        by_status = {
            r["_id"]: r
            for r in col.aggregate([
                {"$group": {"_id": "$status", "count": {"$sum": 1}, "value": {"$sum": "$subtotal"}}}
            ])
        }
        total = sum(r["count"] for r in by_status.values())
        value = sum(r["value"] for s, r in by_status.items() if s != "Cancelled")

        latest = list(
            col.find({}, {"orderId": 1, "sellerId": 1, "buyer": 1, "subtotal": 1, "status": 1, "placedAt": 1})
            .sort("placedAt", -1)
            .limit(limit)
        )
        return {
            "orders": total,
            "orderValue": value,
            "newOrders": by_status.get("Placed", {}).get("count", 0),
            "delivered": by_status.get("Delivered", {}).get("count", 0),
            "latest": [{
                "id": o.get("orderId") or str(o["_id"]),
                "sellerId": str(o.get("sellerId", "")),
                "buyer": o.get("buyer", ""),
                "subtotal": o.get("subtotal", 0),
                "status": o.get("status", ""),
                "placedAt": o.get("placedAt"),
            } for o in latest],
        }
        
    @staticmethod
    def dashboard_counts():
        col = mongo.db.lala_store_shop
        return {
            "shops": col.count_documents({}),
            "shopsPending": col.count_documents({"status": "Pending"}),   # <-- field name used by mapShop for "Pending"
        }

    @staticmethod
    def names_by_ids(ids):
        oids = [ObjectId(i) for i in set(ids) if ObjectId.is_valid(str(i))]
        return {
            str(s["_id"]): s.get("shop") or s.get("shopName") or "-"
            for s in mongo.db.lala_store_shop.find({"_id": {"$in": oids}}, {"shop": 1, "shopName": 1})
        }
        
         
class LalaStoreOrderAdmin:

    @staticmethod
    def orders_page(offset=0, limit=10, search="", status="All"):
        match: dict = {}
        if status and status != "All":
            match["status"] = status

        shops_col = mongo.db.lala_store_shop
        if search:
            rx = {"$regex": re.escape(search), "$options": "i"}
            ors = [{"orderId": rx}, {"buyer": rx}, {"mobile": rx}]
            shop_ids = [str(x["_id"]) for x in shops_col.find({"shop": rx}, {"_id": 1}).limit(200)]
            if shop_ids:
                ors.append({"sellerId": {"$in": shop_ids}})
            match["$or"] = ors

        col = mongo.db.lala_store_order
        total = col.count_documents(match)

        # "lines" is not needed in the list, so leave it out (smaller response)
        docs = list(
            col.find(match, {"lines": 0})
            .sort([("placedAt", -1), ("_id", -1)])
            .skip(offset).limit(limit)
        )

        oids = [ObjectId(i) for i in {str(d.get("sellerId", "")) for d in docs} if ObjectId.is_valid(i)]
        names = {
            str(s["_id"]): s.get("shop") or s.get("shopName") or "-"
            for s in shops_col.find({"_id": {"$in": oids}}, {"shop": 1, "shopName": 1})
        }

        def iso(v):
            return v.isoformat() if isinstance(v, (datetime, date)) else (v or "")

        rows = []
        for d in docs:
            rows.append({
                "id": str(d.get("orderId") or d["_id"]),
                "sellerId": str(d.get("sellerId", "")),
                "shopName": names.get(str(d.get("sellerId", "")), "-"),
                "customerId": str(d.get("customerId") or ""),
                "buyer": d.get("buyer", ""),
                "mobile": str(d.get("mobile", "")),
                "address": d.get("address", ""),
                "landmark": d.get("landmark", ""),
                "subtotal": d.get("subtotal", 0),
                "fee": d.get("fee", 0),
                "status": d.get("status", "Placed"),
                "placedAt": iso(d.get("placedAt")),
                "updatedAt": iso(d.get("updatedAt")),
            })
        return rows, total

    @staticmethod
    def customers_page(offset=0, limit=10, search=""):
        key = {"$cond": [
            {"$gt": [{"$strLenCP": {"$toString": {"$ifNull": ["$customerId", ""]}}}, 0]},
            {"$toString": "$customerId"},
            {"$toString": {"$ifNull": ["$mobile", ""]}},
        ]}
        pipeline = [
            {"$sort": {"placedAt": -1}},                      # newest first, so $first = latest order
            {"$group": {
                "_id": key,
                "name": {"$first": "$buyer"},
                "mobile": {"$first": "$mobile"},
                "address": {"$first": "$address"},
                "landmark": {"$first": "$landmark"},
                "orders": {"$sum": 1},
                "spent": {"$sum": {"$cond": [{"$eq": ["$status", "Cancelled"]}, 0, {"$ifNull": ["$subtotal", 0]}]}},
                "last": {"$max": "$placedAt"},
                "shopSet": {"$addToSet": "$sellerId"},
            }},
        ]
        if search:
            rx = {"$regex": re.escape(search), "$options": "i"}
            pipeline.append({"$match": {"$or": [{"name": rx}, {"mobile": rx}]}})
        pipeline.append({"$facet": {
            "rows": [
                {"$sort": {"spent": -1, "_id": 1}},
                {"$skip": offset},
                {"$limit": limit},
            ],
            "total": [{"$count": "n"}],
        }})

        res = list(mongo.db.lala_store_order.aggregate(pipeline, allowDiskUse=True))
        res = res[0] if res else {"rows": [], "total": []}
        total = res["total"][0]["n"] if res["total"] else 0

        rows = []
        for r in res["rows"]:
            last = r.get("last")
            rows.append({
                "key": r["_id"],
                "name": r.get("name", ""),
                "mobile": str(r.get("mobile", "")),
                "address": r.get("address", ""),
                "landmark": r.get("landmark", ""),
                "orders": r.get("orders", 0),
                "shops": len(r.get("shopSet", [])),
                "spent": r.get("spent", 0),
                "last": last.isoformat() if isinstance(last, (datetime, date)) else (last or ""),
            })
        return rows, total