from utils.database import mongo
from datetime import datetime, timezone
import uuid

ABOUT_FIELDS = ("headline", "body", "image")
POLICY_FIELDS = ("shipping", "returns", "privacy", "terms")
CONTACT_FIELDS = ("email", "phone", "address", "hours")
BLOG_FIELDS = ("id", "title", "body", "image") # <-- ADDED FOR BLOGS

def _pick(src, fields) -> dict:
    src = src if isinstance(src, dict) else {}
    return {f: str(src.get(f) or "") for f in fields}

def _clean_faqs(raw) -> list:
    out = []
    for f in raw if isinstance(raw, list) else []:
        if not isinstance(f, dict):
            continue
        q = str(f.get("q") or "").strip()
        a = str(f.get("a") or "").strip()
        if q and a:
            out.append({"id": str(f.get("id") or uuid.uuid4().hex[:10]), "q": q, "a": a})
    return out

# NEW: Clean and validate the incoming blogs array
def _clean_blogs(raw) -> list:
    out = []
    for b in raw if isinstance(raw, list) else []:
        if not isinstance(b, dict):
            continue
        # Require at least a title
        title = str(b.get("title") or "").strip()
        if title:
            out.append({
                "id": str(b.get("id") or uuid.uuid4().hex[:10]),
                "title": title,
                "body": str(b.get("body") or ""),
                "image": str(b.get("image") or "")
            })
    return out

def normalize(data: dict) -> dict:
    """Same shape the StoreContent page uses."""
    data = data or {}
    return {
        "about": _pick(data.get("about"), ABOUT_FIELDS),
        "policies": _pick(data.get("policies"), POLICY_FIELDS),
        "faqs": _clean_faqs(data.get("faqs")),
        "contact": _pick(data.get("contact"), CONTACT_FIELDS),
        "blogs": _clean_blogs(data.get("blogs")), # <-- ADDED BLOGS TO NORMALIZE
    }

def empty_content(seller_id: str) -> dict:
    d = normalize({})
    d["sellerId"] = seller_id
    return d

class LalaStoreContent:
    @staticmethod
    def _serialize(doc: dict) -> dict:
        doc["_id"] = str(doc["_id"])
        for k, v in doc.items():
            if isinstance(v, datetime):
                doc[k] = v.isoformat()
        return doc

    @staticmethod
    def find_by_seller(seller_id: str) -> dict:
        doc = mongo.db.lala_store_storecontent.find_one({"sellerId": seller_id})
        if not doc:
            return empty_content(seller_id)
        return LalaStoreContent._serialize(doc)

    @staticmethod
    def save_content(seller_id: str, data: dict) -> dict:
        content = normalize(data)
        now = datetime.now(timezone.utc)
        mongo.db.lala_store_storecontent.update_one(
            {"sellerId": seller_id},
            {
                "$set": {**content, "UpdateAt": now},
                "$setOnInsert": {"sellerId": seller_id, "CreateAt": now},
            },
            upsert=True,
        )
        return content

    @staticmethod
    def delete_content(seller_id: str) -> bool:
        result = mongo.db.lala_store_storecontent.delete_one({"sellerId": seller_id})
        return result.deleted_count > 0