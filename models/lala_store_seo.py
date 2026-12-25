# models/lala_store_seo.py
# SEO / meta tag settings, one document per shop, saved in MongoDB.
from datetime import datetime, timezone

from utils.database import mongo


class LalaStoreSeo:
    @staticmethod
    def upsert(seller_id: str, fields: dict):
        data = dict(fields)
        data["sellerId"] = seller_id
        data["UpdateAt"] = datetime.now(timezone.utc)
        mongo.db.lala_store_seo.update_one(
            {"sellerId": seller_id}, {"$set": data}, upsert=True
        )

    @staticmethod
    def find(seller_id: str):
        doc = mongo.db.lala_store_seo.find_one({"sellerId": seller_id})
        if not doc:
            return None
        doc["_id"] = str(doc["_id"])
        for k, v in doc.items():
            if isinstance(v, datetime):
                doc[k] = v.isoformat()
        return doc