from utils.database import mongo
from datetime import datetime, timezone
from urllib.parse import urlparse
import pymongo

# One social-links document per shop (sellerId is unique).
SOCIAL_FIELDS = ("facebook", "twitter", "instagram", "linkedin", "youtube", "pinterest")

SOCIAL_LABELS = {
    "facebook": "Facebook URL",
    "twitter": "Twitter URL",
    "instagram": "Instagram URL",
    "linkedin": "Linkedin URL",
    "youtube": "YouTube URL",
    "pinterest": "Pinterest URL",
}

MAX_URL_LENGTH = 300


def clean_url(field: str, value) -> str:
    """Empty is allowed (link not used). Otherwise it must be a full http(s) link."""
    value = str(value or "").strip()
    if not value:
        return ""
    label = SOCIAL_LABELS.get(field, field)
    if len(value) > MAX_URL_LENGTH:
        raise ValueError(f"{label} is too long")
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"{label} must be a full link starting with https://")
    return value


class LalaStoreSocial:
    _indexes_ready = False

    def __init__(
        self, seller_id: str,
        facebook: str = "", twitter: str = "", instagram: str = "",
        linkedin: str = "", youtube: str = "", pinterest: str = "",
        CreateAt: datetime = None, UpdateAt: datetime = None,
    ):
        self.seller_id = seller_id
        self.facebook = clean_url("facebook", facebook)
        self.twitter = clean_url("twitter", twitter)
        self.instagram = clean_url("instagram", instagram)
        self.linkedin = clean_url("linkedin", linkedin)
        self.youtube = clean_url("youtube", youtube)
        self.pinterest = clean_url("pinterest", pinterest)
        self.CreateAt = CreateAt or datetime.now(timezone.utc)
        self.UpdateAt = UpdateAt or self.CreateAt

    def links(self):
        return {f: getattr(self, f) for f in SOCIAL_FIELDS}

    def json(self):
        return {
            "sellerId": self.seller_id,
            **self.links(),
            "CreateAt": self.CreateAt, "UpdateAt": self.UpdateAt,
        }

    @staticmethod
    def ensure_indexes():
        """A shop can have only one social-links document."""
        if LalaStoreSocial._indexes_ready:
            return
        mongo.db.lala_store_social.create_index("sellerId", unique=True)
        LalaStoreSocial._indexes_ready = True

    def save(self):
        """Create the document, or replace the links if the shop already has one."""
        LalaStoreSocial.ensure_indexes()
        now = datetime.now(timezone.utc)
        return mongo.db.lala_store_social.update_one(
            {"sellerId": self.seller_id},
            {
                "$set": {**self.links(), "UpdateAt": now},
                "$setOnInsert": {"CreateAt": now},
            },
            upsert=True,
        )

    @staticmethod
    def _serialize(doc: dict) -> dict:
        doc["_id"] = str(doc["_id"])
        for k, v in doc.items():
            if isinstance(v, datetime):
                doc[k] = v.isoformat()
        # Make sure every link is always present
        for f in SOCIAL_FIELDS:
            doc.setdefault(f, "")
        return doc

    @staticmethod
    def find_by_seller(seller_id: str):
        doc = mongo.db.lala_store_social.find_one({"sellerId": seller_id})
        return LalaStoreSocial._serialize(doc) if doc else None

    @staticmethod
    def update_links(seller_id: str, data: dict) -> bool:
        """Change only the links that are sent. Returns False if the shop has none saved."""
        changes = {f: clean_url(f, data[f]) for f in SOCIAL_FIELDS if f in data}
        if not changes:
            return False
        changes["UpdateAt"] = datetime.now(timezone.utc)
        result = mongo.db.lala_store_social.update_one(
            {"sellerId": seller_id}, {"$set": changes}
        )
        return result.matched_count > 0

    @staticmethod
    def delete_links(seller_id: str) -> bool:
        result = mongo.db.lala_store_social.delete_one({"sellerId": seller_id})
        return result.deleted_count > 0