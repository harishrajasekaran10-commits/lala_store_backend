from utils.database import mongo
from datetime import datetime, timezone
from pymongo.errors import DuplicateKeyError


def _clean_coupon(data: dict) -> dict:
    data = data or {}
    return {
        "code": str(data.get("code") or "").strip().upper(),
        "discountType": str(data.get("discountType") or "flat"),
        "discountValue": float(data.get("discountValue") or 0),
        "expiryDate": str(data.get("expiryDate") or ""),
        "usageLimit": int(data["usageLimit"]) if data.get("usageLimit") else None,
        "isActive": bool(data.get("isActive", True)),
    }


class LalaStoreCoupon:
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

    # ---------- CREATE ----------
    @staticmethod
    def create_coupon(seller_id: str, data: dict) -> dict:
        coupon = _clean_coupon(data)

        if mongo.db.lala_store_coupons.find_one({
                "sellerId": seller_id,
                "code": coupon["code"]
            }):
                return {
                    "success": False,
                    "message": "Coupon code already exists",
                    "duplicate": True
                }

        now = datetime.now(timezone.utc)
        coupon.update({
            "sellerId": seller_id,
            "usedCount": 0,
            "CreateAt": now,
            "UpdateAt": now,
        })
        result = mongo.db.lala_store_coupons.insert_one(coupon)
        inserted = mongo.db.lala_store_coupons.find_one({"_id": result.inserted_id})
        return LalaStoreCoupon._serialize(inserted)

    # ---------- READ ----------
    @staticmethod
    def find_by_seller(seller_id: str) -> list:
        docs = mongo.db.lala_store_coupons.find({"sellerId": seller_id}).sort("CreateAt", -1)
        return [LalaStoreCoupon._serialize(d) for d in docs]

    # ---------- VALIDATE (with per-user check) ----------
    @staticmethod
    def validate_coupon(seller_id: str, code: str, cart_total: float, user_id: str = None) -> dict:
        code = str(code or "").strip().upper()
        if not code:
            raise ValueError("Coupon code is required")

        coupon = mongo.db.lala_store_coupons.find_one({"code": code})
        if not coupon:
            raise ValueError("Invalid coupon code")
        if str(coupon.get("sellerId")) != str(seller_id):
            raise ValueError("Coupon is not valid for this seller")
        if not coupon.get("isActive", True):
            raise ValueError("Coupon is inactive")

        expiry = coupon.get("expiryDate")
        if expiry:
            try:
                if datetime.fromisoformat(expiry).date() < datetime.now(timezone.utc).date():
                    raise ValueError("Coupon has expired")
            except ValueError:
                raise ValueError("Invalid expiry date on coupon")

        usage_limit = coupon.get("usageLimit")
        if usage_limit is not None and coupon.get("usedCount", 0) >= usage_limit:
            raise ValueError("Coupon usage limit reached")

        # 🔒 Per-user: one coupon, one time
        # 🔒 Per-user: one coupon, one time
        if user_id:
            already = mongo.db.lala_store_coupon_redemptions.find_one({
                "couponId": coupon["_id"],
                "userId": str(user_id),
            })

            if already:
                return {
                    "success": False,
                    "message": "You have already used this coupon",
                    "alreadyUsed": True,
                    "discountAmount": 0,
                    "couponId": str(coupon["_id"]),
                }

        if cart_total < float(coupon.get("minOrderValue") or 0):
            raise ValueError(f"Minimum order value of ₹{coupon['minOrderValue']} required")

        # ---- compute discount (this was MISSING in your file) ----
        if coupon["discountType"] == "flat":
            discount = float(coupon["discountValue"])
        else:
            discount = (cart_total * float(coupon["discountValue"])) / 100.0
            if coupon.get("maxDiscount") and discount > float(coupon["maxDiscount"]):
                discount = float(coupon["maxDiscount"])

        discount = min(discount, cart_total)
        return {
            "code": coupon["code"],
            "discountAmount": round(discount),
            "couponId": str(coupon["_id"]),
        }

    # ---------- REDEEM (per-user, atomic) ----------
    @staticmethod
    def redeem_coupon(coupon_id: str, user_id: str, order_id: str = None) -> bool:
        from bson import ObjectId

        # 1) insert redemption row — fails if already used by this user
        try:
            mongo.db.lala_store_coupon_redemptions.insert_one({
                "couponId": ObjectId(coupon_id),
                "userId": str(user_id),
                "orderId": order_id,
                "usedAt": datetime.now(timezone.utc),
            })
        except DuplicateKeyError:
            raise ValueError("You have already used this coupon")

        # 2) bump global usedCount
        mongo.db.lala_store_coupons.update_one(
            {"_id": ObjectId(coupon_id)},
            {"$inc": {"usedCount": 1}, "$set": {"UpdateAt": datetime.now(timezone.utc)}},
        )
        return True

    # ---------- DELETE ----------
    @staticmethod
    def delete_coupon(seller_id: str, code: str) -> bool:
        result = mongo.db.lala_store_coupons.delete_one(
            {"sellerId": seller_id, "code": str(code).strip().upper()}
        )
        return result.deleted_count > 0