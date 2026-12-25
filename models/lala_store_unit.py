# models/lala_store_unit.py
# Units of measure (pcs, kg, litre ...). One list per shop, saved in MongoDB.
import re
from datetime import datetime, timezone

import pymongo
from utils.database import mongo


class LalaStoreUnit:
    def __init__(self, seller_id: str, name: str, CreateAt: datetime = None):
        self.seller_id = seller_id
        self.name = name
        self.CreateAt = CreateAt or datetime.now(timezone.utc)

    def json(self):
        return {"sellerId": self.seller_id, "name": self.name, "CreateAt": self.CreateAt}

    def save(self):
        return mongo.db.lala_store_unit.insert_one(self.json())

    @staticmethod
    def _serialize(doc: dict) -> dict:
        doc["_id"] = str(doc["_id"])
        for k, v in doc.items():
            if isinstance(v, datetime):
                doc[k] = v.isoformat()
        return doc

    @staticmethod
    def find_all(seller_id: str = None):
        query = {"sellerId": seller_id} if seller_id else {}
        docs = list(mongo.db.lala_store_unit.find(query, sort=[("CreateAt", pymongo.ASCENDING)]))
        return [LalaStoreUnit._serialize(d) for d in docs]

    @staticmethod
    def exists(seller_id: str, name: str) -> bool:
        """Case-insensitive duplicate check inside one shop."""
        pattern = {"$regex": f"^{re.escape(name)}$", "$options": "i"}
        return mongo.db.lala_store_unit.find_one({"sellerId": seller_id, "name": pattern}) is not None