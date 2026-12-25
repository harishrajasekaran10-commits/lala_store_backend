from utils.database import mongo
from datetime import datetime, timezone
from bson import ObjectId
from pymongo.errors import DuplicateKeyError
from models.lalastore_shopname import LalaStoreShopName


def _clean_user(data: dict, *, is_update: bool = False) -> dict:
    data = data or {}
    out = {}

    if not is_update or "name" in data:
        out["name"] = str(data.get("name") or "").strip()

    if not is_update or "mobile" in data:
        out["mobile"] = str(data.get("mobile") or "").strip()

    # Sanitize module permissions object
    if not is_update or "permissions" in data:
        perms = data.get("permissions") or {}
        if not isinstance(perms, dict):
            raise ValueError("permissions must be a dictionary of modules")
        
        clean_perms = {}
        for module_id, actions in perms.items():
            if isinstance(actions, dict):
                clean_perms[module_id] = {
                    "view": bool(actions.get("view", False)),
                    "create": bool(actions.get("create", False)),
                    "edit": bool(actions.get("edit", False)),
                    "delete": bool(actions.get("delete", False)),
                }
        out["permissions"] = clean_perms

    if not is_update or "isActive" in data:
        out["isActive"] = bool(data.get("isActive", True))

    return out


class LalaStoreSubUser:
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
    def create_user(parent_seller_id: str, data: dict) -> dict:
        seller_id = str(parent_seller_id or "").strip()
        if not seller_id:
            raise ValueError("sellerId is required")

        # Parent shop must exist
        if not mongo.db.lala_store_shop.find_one({"_id": ObjectId(seller_id)}):
            raise ValueError("Parent shop not found")

        user = _clean_user(data)

        if not user.get("name"):
            raise ValueError("name is required")
        if not user.get("mobile"):
            raise ValueError("mobile is required")
        if not user["mobile"].isdigit() or len(user["mobile"]) < 10:
            raise ValueError("Enter a valid 10-digit mobile number")

        # Unique mobile per parent
        if mongo.db.lala_store_sub_users.find_one({
            "parentSellerId": seller_id, "mobile": user["mobile"]
        }):
            return {"success": False, "message": "A user with this mobile already exists"}

        now = datetime.now(timezone.utc)
        user.update({
            "parentSellerId": seller_id,
            "CreateAt": now,
            "UpdateAt": now,
        })

        try:
            result = mongo.db.lala_store_sub_users.insert_one(user)
        except DuplicateKeyError:
            return {"success": False, "message": "A user with this mobile already exists"}

        inserted = mongo.db.lala_store_sub_users.find_one({"_id": result.inserted_id})
        return {"success": True, "user": LalaStoreSubUser._serialize(inserted)}

    # ---------- READ ----------
    @staticmethod
    def find_by_seller(parent_seller_id: str) -> list:
        docs = (
            mongo.db.lala_store_sub_users
            .find({"parentSellerId": str(parent_seller_id)})
            .sort("CreateAt", -1)
        )
        return [LalaStoreSubUser._serialize(d) for d in docs]

    @staticmethod
    def find_one(parent_seller_id: str, user_id: str) -> dict:
        doc = mongo.db.lala_store_sub_users.find_one({
            "_id": ObjectId(user_id),
            "parentSellerId": str(parent_seller_id),
        })
        return LalaStoreSubUser._serialize(doc)

    # ---------- UPDATE ----------
    @staticmethod
    def update_user(parent_seller_id: str, user_id: str, data: dict) -> dict:
        patch = _clean_user(data, is_update=True)

        if not patch:
            raise ValueError("Nothing to update")

        patch["UpdateAt"] = datetime.now(timezone.utc)

        result = mongo.db.lala_store_sub_users.update_one(
            {"_id": ObjectId(user_id), "parentSellerId": str(parent_seller_id)},
            {"$set": patch},
        )
        if result.matched_count == 0:
            return {"success": False, "message": "User not found"}

        doc = mongo.db.lala_store_sub_users.find_one({"_id": ObjectId(user_id)})
        return {"success": True, "user": LalaStoreSubUser._serialize(doc)}

    # ---------- TOGGLE ACTIVE ----------
    @staticmethod
    def toggle_active(parent_seller_id: str, user_id: str, is_active: bool) -> dict:
        result = mongo.db.lala_store_sub_users.update_one(
            {"_id": ObjectId(user_id), "parentSellerId": str(parent_seller_id)},
            {"$set": {"isActive": bool(is_active), "UpdateAt": datetime.now(timezone.utc)}},
        )
        if result.matched_count == 0:
            return {"success": False, "message": "User not found"}
        return {"success": True}

    # ---------- DELETE ----------
    @staticmethod
    def delete_user(parent_seller_id: str, user_id: str) -> bool:
        result = mongo.db.lala_store_sub_users.delete_one({
            "_id": ObjectId(user_id),
            "parentSellerId": str(parent_seller_id),
        })
        return result.deleted_count > 0
    
    @staticmethod
    def find_by_mobile(mobile: str):
        sub_user = mongo.db.lala_store_sub_users.find_one({
            "mobile": (mobile or "").strip(),
            "isActive": True
        })

        if not sub_user:
            return None

        # Fetch parent shop using parentSellerId
        parent_shop = mongo.db.lala_store_shop.find_one({
            "_id": ObjectId(sub_user["parentSellerId"])
        })

        if not parent_shop:
            return None

        return {
            "subUser": LalaStoreSubUser._serialize(sub_user),
            "shop": LalaStoreShopName._serialize(parent_shop)
        }