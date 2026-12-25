from utils.database import mongo
from datetime import datetime, timezone, timedelta
import re
import pymongo
from bson import ObjectId
from bson.errors import InvalidId

# Lead workflow: every new request starts as "New".
DEMO_STATUSES = ("New", "Contacted", "Scheduled", "Completed", "Purchased", "Dropped", "No Show", "Cancelled")

COLLECTION = "lala_store_demo_request"


class LalaStoreRequestDemo:
    def __init__(
        self, name: str, email: str, mobile: str, when: str,
        existing: str, company: str = "", language: str = "",
        interest: str = "", timeline: str = "", notes: str = "",
        status: str = "New", ip: str = "", user_agent: str = "",
        CreateAt: datetime = None, UpdateAt: datetime = None,
    ):
        # ip / user_agent are accepted only so existing route code keeps
        # working; they are NOT stored in the database.
        self.name = name
        self.email = email
        self.mobile = mobile
        self.company = company
        self.when = when                  # "YYYY-MM-DDTHH:mm" from datetime-local
        self.language = language
        self.interest = interest
        self.timeline = timeline
        self.existing = existing          # "Yes" / "No" (already sells online)
        self.notes = notes
        self.status = status if status in DEMO_STATUSES else "New"
        self.CreateAt = CreateAt or datetime.now(timezone.utc)
        self.UpdateAt = UpdateAt

    def json(self):
        return {
            "name": self.name, "email": self.email, "mobile": self.mobile,
            "company": self.company, "when": self.when,
            "preferredAt": self._parse_when(self.when),
            "language": self.language, "interest": self.interest,
            "timeline": self.timeline, "alreadySellOnline": self.existing,
            "notes": self.notes, "status": self.status,
            "CreateAt": self.CreateAt, "UpdateAt": self.UpdateAt,
        }

    @staticmethod
    def _parse_when(value: str):
        # datetime-local sends "2026-11-20T15:30" (no timezone)
        try:
            return datetime.fromisoformat(value)
        except (ValueError, TypeError):
            return None

    def save(self):
        return mongo.db[COLLECTION].insert_one(self.json())

    @staticmethod
    def _serialize(doc: dict) -> dict:
        doc["_id"] = str(doc["_id"])
        doc.setdefault("status", "New")
        for k, v in doc.items():
            if isinstance(v, datetime):
                doc[k] = v.isoformat()
        return doc

    @staticmethod
    def _oid(id_str: str):
        try:
            return ObjectId(id_str)
        except (InvalidId, TypeError):
            return None

    @staticmethod
    def find_recent_duplicate(mobile: str, when: str, minutes: int = 10):
        """Same mobile + same slot submitted again within a few minutes
        (double click / refresh) is treated as the same request."""
        since = datetime.now(timezone.utc) - timedelta(minutes=minutes)
        return mongo.db[COLLECTION].find_one(
            {"mobile": mobile, "when": when, "CreateAt": {"$gte": since}}
        )

    @staticmethod
    def find_all(status: str = None, search: str = None, limit: int = 25, skip: int = 0):
        query = {}
        if status in DEMO_STATUSES:
            query["status"] = status
        if search:
            rx = {"$regex": re.escape(search), "$options": "i"}
            query["$or"] = [{"name": rx}, {"email": rx}, {"mobile": rx}, {"company": rx}]
        cursor = (
            mongo.db[COLLECTION].find(query)
            .sort("CreateAt", pymongo.DESCENDING)
            .skip(skip).limit(limit)
        )
        total = mongo.db[COLLECTION].count_documents(query)
        return [LalaStoreRequestDemo._serialize(d) for d in cursor], total

    @staticmethod
    def find_by_id(demo_id: str):
        oid = LalaStoreRequestDemo._oid(demo_id)
        if not oid:
            return None
        doc = mongo.db[COLLECTION].find_one({"_id": oid})
        return LalaStoreRequestDemo._serialize(doc) if doc else None

    @staticmethod
    def update_demo(demo_id: str, data: dict) -> bool:
        oid = LalaStoreRequestDemo._oid(demo_id)
        if not oid:
            return False
        clean = {}
        if "status" in data:
            clean["status"] = data["status"]
        if "adminNotes" in data:
            clean["adminNotes"] = str(data["adminNotes"])[:1000]
        if not clean:
            return False
        clean["UpdateAt"] = datetime.now(timezone.utc)
        result = mongo.db[COLLECTION].update_one({"_id": oid}, {"$set": clean})
        return result.matched_count > 0

    @staticmethod
    def delete_demo(demo_id: str) -> bool:
        oid = LalaStoreRequestDemo._oid(demo_id)
        if not oid:
            return False
        result = mongo.db[COLLECTION].delete_one({"_id": oid})
        return result.deleted_count > 0