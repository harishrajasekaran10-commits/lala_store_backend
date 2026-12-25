from utils.database import mongo
from datetime import datetime, timezone
import uuid

# One Coming Soon document per shop (sellerId is unique).
# It holds the on/off switch, launch date, message and the list of banners.

BANNER_TYPES = ("Popup", "Top Banner")
DEFAULT_MESSAGE = "We are working hard to launch our store soon! Stay tuned."

MAX_MESSAGE = 500
MAX_BANNERS = 5
MAX_TITLE = 100
# Banner images can be saved as data:image/... text. Keep each one under about
# 1.5 MB so the whole document stays far below MongoDB's 16 MB limit.
MAX_IMAGE_CHARS = 2_000_000


def clean_enabled(value) -> bool:
    if not isinstance(value, bool):
        raise ValueError("enabled must be true or false")
    return value


def clean_launch_date(value) -> str:
    """Empty is allowed. Otherwise it must be a real date like 2026-12-31."""
    value = str(value or "").strip()
    if not value:
        return ""
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        raise ValueError("Launch date must be a valid date (YYYY-MM-DD)")
    return value


def clean_message(value) -> str:
    value = str(value or "").strip()
    if len(value) > MAX_MESSAGE:
        raise ValueError(f"Message can be at most {MAX_MESSAGE} characters")
    return value


def clean_banners(value) -> list:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("banners must be a list")
    if len(value) > MAX_BANNERS:
        raise ValueError(f"You can add at most {MAX_BANNERS} banners")

    cleaned, seen = [], set()
    for i, b in enumerate(value, start=1):
        if not isinstance(b, dict):
            raise ValueError(f"Banner {i} is not valid")

        title = str(b.get("title") or "").strip()
        if not title:
            raise ValueError(f"Banner {i} needs a title")
        if len(title) > MAX_TITLE:
            raise ValueError(f"Banner {i} title can be at most {MAX_TITLE} characters")

        btype = str(b.get("type") or "").strip()
        if btype not in BANNER_TYPES:
            raise ValueError(f"Banner {i} type must be one of: {', '.join(BANNER_TYPES)}")

        image = str(b.get("image") or "").strip()
        if not image:
            raise ValueError(f"Banner {i} needs an image")
        if not image.startswith(("http://", "https://", "data:image/")):
            raise ValueError(f"Banner {i} image must be a link or an uploaded image")
        if len(image) > MAX_IMAGE_CHARS:
            raise ValueError(f"Banner {i} image is too large. Choose a smaller one")

        bid = str(b.get("id") or "").strip()[:40]
        if not bid or bid in seen:
            bid = uuid.uuid4().hex[:8]
        seen.add(bid)

        cleaned.append({"id": bid, "title": title, "type": btype, "image": image})
    return cleaned


class LalaStoreComingSoon:
    _indexes_ready = False

    def __init__(
        self, seller_id: str, enabled=False, launch_date: str = "",
        message: str = DEFAULT_MESSAGE, banners: list = None,
        CreateAt: datetime = None, UpdateAt: datetime = None,
    ):
        self.seller_id = seller_id
        self.enabled = clean_enabled(enabled)
        self.launch_date = clean_launch_date(launch_date)
        self.message = clean_message(message)
        self.banners = clean_banners(banners)
        self.CreateAt = CreateAt or datetime.now(timezone.utc)
        self.UpdateAt = UpdateAt or self.CreateAt

    def settings(self):
        return {
            "enabled": self.enabled,
            "launchDate": self.launch_date,
            "message": self.message,
            "banners": self.banners,
        }

    def json(self):
        return {
            "sellerId": self.seller_id,
            **self.settings(),
            "CreateAt": self.CreateAt, "UpdateAt": self.UpdateAt,
        }

    @staticmethod
    def ensure_indexes():
        """A shop can have only one Coming Soon document."""
        if LalaStoreComingSoon._indexes_ready:
            return
        mongo.db.lala_store_coming_soon.create_index("sellerId", unique=True)
        LalaStoreComingSoon._indexes_ready = True

    def save(self):
        """Create the document, or replace the settings if the shop already has one."""
        LalaStoreComingSoon.ensure_indexes()
        now = datetime.now(timezone.utc)
        return mongo.db.lala_store_coming_soon.update_one(
            {"sellerId": self.seller_id},
            {
                "$set": {**self.settings(), "UpdateAt": now},
                "$setOnInsert": {"CreateAt": now},
            },
            upsert=True,
        )

    @staticmethod
    def defaults(seller_id: str) -> dict:
        """What a shop sees before it has saved anything."""
        return {
            "sellerId": seller_id,
            "enabled": False,
            "launchDate": "",
            "message": DEFAULT_MESSAGE,
            "banners": [],
        }

    @staticmethod
    def _serialize(doc: dict) -> dict:
        doc["_id"] = str(doc["_id"])
        for k, v in doc.items():
            if isinstance(v, datetime):
                doc[k] = v.isoformat()
        doc.setdefault("enabled", False)
        doc.setdefault("launchDate", "")
        doc.setdefault("message", DEFAULT_MESSAGE)
        doc.setdefault("banners", [])
        return doc

    @staticmethod
    def find_by_seller(seller_id: str):
        doc = mongo.db.lala_store_coming_soon.find_one({"sellerId": seller_id})
        return LalaStoreComingSoon._serialize(doc) if doc else None

    @staticmethod
    def update_settings(seller_id: str, data: dict) -> bool:
        """Change only the fields that are sent. Returns False if nothing saved yet."""
        changes = {}
        if "enabled" in data:
            changes["enabled"] = clean_enabled(data["enabled"])
        if "launchDate" in data:
            changes["launchDate"] = clean_launch_date(data["launchDate"])
        if "message" in data:
            changes["message"] = clean_message(data["message"])
        if "banners" in data:
            changes["banners"] = clean_banners(data["banners"])
        if not changes:
            return False
        changes["UpdateAt"] = datetime.now(timezone.utc)
        result = mongo.db.lala_store_coming_soon.update_one(
            {"sellerId": seller_id}, {"$set": changes}
        )
        return result.matched_count > 0

    @staticmethod
    def delete_settings(seller_id: str) -> bool:
        result = mongo.db.lala_store_coming_soon.delete_one({"sellerId": seller_id})
        return result.deleted_count > 0