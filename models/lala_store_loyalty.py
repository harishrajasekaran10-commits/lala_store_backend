from utils.database import mongo
from datetime import datetime, timezone, timedelta
from bson import ObjectId
from pymongo.errors import DuplicateKeyError


def _clean_settings(data: dict) -> dict:
    data = data or {}

    def num(key, default=0.0, minimum=0.0):
        try:
            v = float(data.get(key, default))
        except (TypeError, ValueError):
            v = float(default)
        return max(minimum, v)

    return {
        "enabled": bool(data.get("enabled", False)),
        "spendAmount": num("spendAmount", 100.0, 1.0),        # ₹ needed per earn block
        "pointsPerSpend": num("pointsPerSpend", 1.0, 1.0),      # points per block
        "pointValue": num("pointValue", 1.0, 0.01),             # ₹ value of 1 point
        "minRedeemPoints": int(num("minRedeemPoints", 10, 0)),
        "maxRedeemPerOrder": int(num("maxRedeemPerOrder", 0, 0)),  # 0 = no cap
        "expiryDays": int(num("expiryDays", 365, 0)),           # 0 = never
    }


class LalaStoreLoyalty:
    # ---------- SERIALIZERS ----------
    @staticmethod
    def _serialize(doc: dict) -> dict:
        if not doc:
            return doc
        out = dict(doc)
        out["_id"] = str(out["_id"])
        for k, v in out.items():
            if isinstance(v, datetime):
                out[k] = v.isoformat()
        return out

    # ---------- SETTINGS ----------
    @staticmethod
    def get_settings(seller_id: str) -> dict:
        doc = mongo.db.lala_store_loyalty_settings.find_one({"sellerId": str(seller_id)})
        if not doc:
            # return defaults so the UI can render even before first save
            return {"sellerId": str(seller_id), **_clean_settings({})}
        return LalaStoreLoyalty._serialize(doc)

    @staticmethod
    def save_settings(seller_id: str, data: dict) -> dict:
        settings = _clean_settings(data)
        now = datetime.now(timezone.utc)

        mongo.db.lala_store_loyalty_settings.update_one(
            {"sellerId": str(seller_id)},
            {
                "$set": {**settings, "UpdateAt": now},
                "$setOnInsert": {"sellerId": str(seller_id), "CreateAt": now},
            },
            upsert=True,
        )
        return LalaStoreLoyalty.get_settings(seller_id)

    # ---------- EARN ----------
    @staticmethod
    def earn_points(seller_id: str, user_id: str, order_id: str, order_total: float) -> dict:
        """
        Award points for a completed/placed order.
        points = floor(order_total / spendAmount) * pointsPerSpend
        """
        if not seller_id or not user_id:
            return {"success": False, "message": "sellerId and userId are required", "points": 0}

        settings = LalaStoreLoyalty.get_settings(seller_id)
        if not settings.get("enabled"):
            return {"success": False, "message": "Loyalty programme is disabled", "points": 0}

        spend_amount = float(settings["spendAmount"])
        points_per = float(settings["pointsPerSpend"])
        if spend_amount <= 0 or points_per <= 0:
            return {"success": False, "message": "Loyalty settings are invalid", "points": 0}

        earned = int((float(order_total) // spend_amount) * points_per)
        if earned <= 0:
            return {"success": True, "points": 0, "message": "Order too small to earn points"}

        now = datetime.now(timezone.utc)
        expiry_days = int(settings.get("expiryDays") or 0)
        expires_at = now + timedelta(days=expiry_days) if expiry_days > 0 else None

        # one earning row per order → idempotent on retries
        try:
            mongo.db.lala_store_loyalty_ledger.insert_one({
                "sellerId": str(seller_id),
                "userId": str(user_id),
                "orderId": str(order_id) if order_id else None,
                "type": "earn",
                "points": earned,
                "expiresAt": expires_at,
                "createdAt": now,
            })
        except DuplicateKeyError:
            return {"success": True, "points": 0, "message": "Points already awarded for this order"}

        # maintain a fast balance doc
        mongo.db.lala_store_loyalty_balances.update_one(
            {"sellerId": str(seller_id), "userId": str(user_id)},
            {
                "$inc": {"balance": earned},
                "$set": {"UpdateAt": now},
                "$setOnInsert": {"sellerId": str(seller_id), "userId": str(user_id), "CreateAt": now},
            },
            upsert=True,
        )

        return {"success": True, "points": earned, "expiresAt": expires_at.isoformat() if expires_at else None}

    # ---------- BALANCE ----------
    @staticmethod
    def get_balance(seller_id: str, user_id: str) -> dict:
        doc = mongo.db.lala_store_loyalty_balances.find_one({
            "sellerId": str(seller_id),
            "userId": str(user_id),
        })
        balance = int(doc.get("balance", 0)) if doc else 0
        return {"sellerId": str(seller_id), "userId": str(user_id), "balance": balance}

    # ---------- REDEEM ----------
    @staticmethod
    def redeem_points(seller_id: str, user_id: str, order_id: str, points: int) -> dict:
        """
        Deduct points and return the rupee discount.
        Enforces: enabled, minRedeemPoints, maxRedeemPerOrder, available balance.
        """
        points = int(points or 0)
        if points <= 0:
            raise ValueError("Points must be greater than 0")

        settings = LalaStoreLoyalty.get_settings(seller_id)
        if not settings.get("enabled"):
            raise ValueError("Loyalty programme is disabled")

        min_redeem = int(settings.get("minRedeemPoints") or 0)
        if points < min_redeem:
            raise ValueError(f"Minimum {min_redeem} points required to redeem")

        max_per_order = int(settings.get("maxRedeemPerOrder") or 0)
        if max_per_order > 0 and points > max_per_order:
            raise ValueError(f"You can redeem at most {max_per_order} points per order")

        available = LalaStoreLoyalty.get_balance(seller_id, user_id)["balance"]
        if points > available:
            raise ValueError(f"Not enough points. Available: {available}")

        # atomic deduct — only if balance is still enough
        res = mongo.db.lala_store_loyalty_balances.update_one(
            {
                "sellerId": str(seller_id),
                "userId": str(user_id),
                "balance": {"$gte": points},
            },
            {
                "$inc": {"balance": -points},
                "$set": {"UpdateAt": datetime.now(timezone.utc)},
            },
        )
        if res.modified_count == 0:
            raise ValueError("Not enough points")

        now = datetime.now(timezone.utc)
        mongo.db.lala_store_loyalty_ledger.insert_one({
            "sellerId": str(seller_id),
            "userId": str(user_id),
            "orderId": str(order_id) if order_id else None,
            "type": "redeem",
            "points": -points,
            "createdAt": now,
        })

        discount = round(points * float(settings["pointValue"]), 2)
        return {
            "success": True,
            "pointsUsed": points,
            "discountAmount": discount,
            "remainingBalance": available - points,
        }

    # ---------- EXPIRY SWEEP ----------
    @staticmethod
    def expire_points(seller_id: str = None) -> dict:
        """
        Call from a cron / on-demand. Marks expired 'earn' rows and
        reduces the balance by any points not yet consumed.
        Simplified model: expire whole earn rows if past expiresAt.
        """
        now = datetime.now(timezone.utc)
        query = {"type": "earn", "expiresAt": {"$ne": None, "$lte": now}, "expired": {"$ne": True}}
        if seller_id:
            query["sellerId"] = str(seller_id)

        expired = 0
        for row in mongo.db.lala_store_loyalty_ledger.find(query):
            remaining = int(row.get("points", 0))
            # deduct whatever is left from balance (never below 0)
            mongo.db.lala_store_loyalty_balances.update_one(
                {
                    "sellerId": row["sellerId"],
                    "userId": row["userId"],
                    "balance": {"$gte": remaining},
                },
                {"$inc": {"balance": -remaining}},
            )
            mongo.db.lala_store_loyalty_ledger.update_one(
                {"_id": row["_id"]},
                {"$set": {"expired": True, "expiredAt": now}},
            )
            mongo.db.lala_store_loyalty_ledger.insert_one({
                "sellerId": row["sellerId"],
                "userId": row["userId"],
                "orderId": row.get("orderId"),
                "type": "expire",
                "points": -remaining,
                "createdAt": now,
            })
            expired += 1

        return {"success": True, "expiredRows": expired}