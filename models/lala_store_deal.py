# models/lala_store_deal.py
import secrets
from datetime import datetime, timedelta, timezone

from pymongo.errors import DuplicateKeyError

from utils.database import mongo

_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_COLLECTION = "lala_store_deal"
MAX_DURATION_HOURS = 720
_indexes_ready = False


def generate_deal_id() -> str:
    """Example: DL-K7M2QX9TBA"""
    return "DL-" + "".join(secrets.choice(_CHARS) for _ in range(10))


def utcnow() -> datetime:
    return datetime.now(timezone.utc)



def parse_dt(value):
    """ISO string / datetime -> aware UTC datetime. Returns None when empty/invalid."""
    if isinstance(value, str) and value.strip():
        try:
            value = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def iso(value):
    """datetime -> ISO string (Z suffix). Anything else is returned unchanged."""
    dt = parse_dt(value) if isinstance(value, datetime) else None
    return dt.isoformat().replace("+00:00", "Z") if dt else value


def parse_duration(value) -> float:
    try:
        hours = float(value)
    except (TypeError, ValueError):
        raise ValueError("durationHours must be a number")
    if not 0 < hours <= MAX_DURATION_HOURS:
        raise ValueError(f"durationHours must be between 1 and {MAX_DURATION_HOURS}")
    return hours


def build_fields(data: dict, existing: dict = None) -> dict:
    """Merge `data` over `existing` and return the normalized deal fields.

    Variants must already be validated by the caller.
    """
    ex = existing or {}

    def pick(key, default=None):
        return data[key] if key in data else ex.get(key, default)

    variants = pick("variants", []) or []
    if variants:
        original = min(v["originalPrice"] for v in variants)
        deal = min(v["dealPrice"] for v in variants)
    else:
        original = float(pick("originalPrice", 0) or 0)
        deal = float(pick("dealPrice", 0) or 0)

    if data.get("durationHours") is not None:
        starts_at = utcnow()
        ends_at = starts_at + timedelta(hours=parse_duration(data["durationHours"]))
    else:
        starts_at = parse_dt(pick("startsAt")) or utcnow()
        ends_at = parse_dt(pick("endsAt"))
        if ends_at is None:
            raise ValueError("endsAt or durationHours is required")

    return {
        "productId": str(pick("productId", "") or "").strip(),
        "appliesTo": "variants" if variants else "product",
        "originalPrice": original,
        "dealPrice": deal,
        "discountPercent": max(round((original - deal) / original * 100), 0) if original > 0 else 0,
        "variants": variants,
        "startsAt": starts_at,
        "endsAt": ends_at,
        "enabled": bool(pick("enabled", True)),
    }


def _ensure_indexes():
    global _indexes_ready
    if _indexes_ready:
        return
    col = mongo.db[_COLLECTION]
    col.create_index("dealId", unique=True)
    col.create_index([("enabled", 1), ("startsAt", 1), ("endsAt", 1)])
    col.create_index("sellerId")
    col.create_index([("productId", 1), ("startsAt", 1), ("endsAt", 1)])
    _indexes_ready = True


class LalaStoreDeal:
    def __init__(self, seller_id: str, fields: dict):
        self.deal_id = generate_deal_id()
        self.mongo_id = None
        self.seller_id = seller_id
        self.fields = fields

    def save(self):
        _ensure_indexes()
        now = utcnow()
        for _ in range(5):
            doc = {
                "dealId": self.deal_id,
                "sellerId": self.seller_id,
                **self.fields,
                "createdAt": now,
                "updatedAt": now,
            }
            try:
                result = mongo.db[_COLLECTION].insert_one(doc)
                self.mongo_id = str(result.inserted_id)
                return result
            except DuplicateKeyError:
                self.deal_id = generate_deal_id()
        raise RuntimeError("Could not generate a unique deal id")