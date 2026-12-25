import re
import calendar
from utils.database import mongo
from datetime import datetime, timezone
import pymongo
from bson import ObjectId
from bson.errors import InvalidId

# Two collections:
#   lala_store_plans          the plans shown on the Upgrade Plan page (one document per plan)
#   lala_store_plan_requests  a shop's upgrade requests (one document per request)
#
# Plans:
# Price keys are the same ones the frontend uses:
#   "monthly" | "yearly-1" | "yearly-2"   ->   [original price, offer price]
# A price key that is missing means "Contact us" on the page.

# price key -> number of months it covers
PRICE_KEYS = {
    "monthly": 1,
    "yearly-1": 12,
    "yearly-2": 24,
}

PLAN_ID_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")

MAX_PLAN_ID = 40
MAX_NAME = 60
MAX_TAGLINE = 200
MAX_FEATURES = 60
MAX_FEATURE = 120

# Fields that can be changed through the update route (planId can't be changed)
UPDATABLE_FIELDS = {"name", "tagline", "prices", "features", "order", "active"}

# Saved the first time the plans are asked for, only when there are none yet.
# After that, change them with the routes below or directly in the database.
#
# NOTE: monthly / yearly-2 values are derived from yearly-1 exactly like
# PricingSettings.tsx does, so every duration has a real price and the
# "Upgrade to ..." button is enabled for all three tabs.
DEFAULT_PLANS = [
    {
        "planId": "welcome",
        "name": "Welcome",
        "tagline": "Start your own online store",
        "prices": {
            "yearly-1": [1699, 999],
            "monthly":  [142, 83],       # round(1699/12), round(999/12)
            "yearly-2": [3398, 1998],    # 1699*2, 999*2
        },
        "features": [
            "1 Online Store.", "30 Products.", "10 Categories.", "Unlimited Orders.",
            "Unlimited Customers.", "5 Blog limits.", "10 Page Limits.", "10 Discount Limits.",
            "Advanced Reports.", "Push Notification Updates.", "Wishlist Features.", "Themes.",
            "Custom JS.", "Cash on Delivery", "QR Code For Store.", "UPI Payment Option.",
            "Offline Payment Options.", "Pickup Locations.", "Free Hosting.",
        ],
    },
    {
        "planId": "starter",
        "name": "Starter Plan",
        "tagline": "Elevate Your E-commerce Journey with this Starter Plan.",
        "prices": {
            "yearly-1": [2699, 1999],
            "monthly":  [225, 167],      # round(2699/12), round(1999/12)
            "yearly-2": [5398, 3998],    # 2699*2, 1999*2
        },
        "features": [
            "1 Online Store.", "100 Products.", "25 Categories.", "Unlimited Orders.",
            "Unlimited Customers.", "25 Blog limits.", "15 Page Limits.", "25 Discount Limits.",
            "1 Staff account.", "100 Product Individual Reports.", "No Inventory management.",
            "Bulk Product Upload.", "Custom JS.", "QR Code For Store.", "Phonepe Payment Options.",
            "Bank Transfer Integrations.", "Pickup Locations.", "Wishlist Features.", "7 Themes.",
            "Free Hosting.",
        ],
    },
    {
        "planId": "intermediate",
        "name": "Intermediate",
        "tagline": "Best for Small Business Owners.",
        "prices": {
            "yearly-1": [4000, 3299],
            "monthly":  [333, 275],      # round(4000/12), round(3299/12)
            "yearly-2": [8000, 6598],    # 4000*2, 3299*2
        },
        "features": [
            "1 Online Store.", "1000 Products.", "100 Categories.", "Unlimited Customers.",
            "Unlimited Orders.", "Unlimited Blogs.", "50 Discount Limits.", "03 Staff accounts.",
            "Advanced Reports.", "500 Product Individual Reports.", "Inventory management.",
            "Bulk Product Upload.", "File Manager access.", "Notification Updates.", "Custom JS.",
            "Cash on Delivery.", "QR Code For Store.", "Bank Transfer Integrations.",
            "Razorpay Gateway Integrations.", "Phonepe Gateway Integrations.", "Pickup Locations.",
            "Wishlist Features.", "7 Themes.", "3 Months WhatsApp Support.", "Free Hosting.",
        ],
    },
    {
        "planId": "professional",
        "name": "Professional",
        "tagline": "Kickstart Your E-commerce Business..",
        "prices": {
            "yearly-1": [5999, 4299],
            "monthly":  [500, 358],      # round(5999/12), round(4299/12)
            "yearly-2": [11998, 8598],   # 5999*2, 4299*2
        },
        "features": [
            "Custom domain Mapping.", "1 Online Store.", "5000 Products.",
            "Phonepe Razorpay Payu Gateway Integrations.", "Shiprocket Delivery Integrations.",
            "250 Categories.", "Unlimited Customers.", "Unlimited Orders.", "Unlimited Blogs.",
            "Unlimited Pages.", "05 Staff accounts.", "Inventory management.", "Bulk Product Upload.",
            "User Activity Tracking.", "Push Notification Updates.", "Custom JS.",
            "QR Code For Store.", "Bank Transfer Integrations.", "Delivery Method Management.",
            "Premium Themes.", "3 Months WhatsApp Support.", "Free Hosting.",
        ],
    },
]


class PlanConflict(ValueError):
    """A plan with this id already exists. Route returns 409."""


def _num(x: float):
    """1999.0 -> 1999, 1999.5 -> 1999.5"""
    return int(x) if float(x).is_integer() else round(x, 2)


def clean_plan_id(value) -> str:
    value = str(value or "").strip().lower()
    if len(value) < 2 or len(value) > MAX_PLAN_ID or not PLAN_ID_RE.match(value):
        raise ValueError(
            f"Plan id can use letters, numbers and hyphens ({2} to {MAX_PLAN_ID} characters)"
        )
    return value


def clean_name(value) -> str:
    value = str(value or "").strip()
    if not value:
        raise ValueError("Plan name is required")
    if len(value) > MAX_NAME:
        raise ValueError(f"Plan name can be at most {MAX_NAME} characters")
    return value


def clean_tagline(value) -> str:
    value = str(value or "").strip()
    if len(value) > MAX_TAGLINE:
        raise ValueError(f"Tagline can be at most {MAX_TAGLINE} characters")
    return value


def clean_prices(value) -> dict:
    """{ "yearly-1": [1699, 999] }  ->  checked and cleaned. Empty is allowed."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("prices must be an object like {\"yearly-1\": [1699, 999]}")

    cleaned = {}
    for key, pair in value.items():
        if key not in PRICE_KEYS:
            raise ValueError(f"Price key must be one of: {', '.join(PRICE_KEYS)}")
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError(f"Price for {key} must be [original price, offer price]")
        try:
            original, offer = float(pair[0]), float(pair[1])
        except (TypeError, ValueError):
            raise ValueError(f"Price for {key} must be numbers")
        if offer <= 0 or original < offer:
            raise ValueError(
                f"Price for {key}: the offer price must be above 0 and not more than the original"
            )
        cleaned[key] = [_num(original), _num(offer)]
    return cleaned


def clean_features(value) -> list:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("features must be a list")
    cleaned = [str(f).strip() for f in value if str(f).strip()]
    if len(cleaned) > MAX_FEATURES:
        raise ValueError(f"A plan can have at most {MAX_FEATURES} features")
    if any(len(f) > MAX_FEATURE for f in cleaned):
        raise ValueError(f"A feature can be at most {MAX_FEATURE} characters")
    return cleaned


def clean_order(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        raise ValueError("order must be a number")


def clean_active(value) -> bool:
    if not isinstance(value, bool):
        raise ValueError("active must be true or false")
    return value


class LalaStorePlan:
    _indexes_ready = False

    def __init__(
        self,
        plan_id: str,
        name: str,
        tagline: str = "",
        prices: dict = None,
        features: list = None,
        order: int = 0,
        active: bool = True,
        CreateAt: datetime = None,
        UpdateAt: datetime = None,
    ):
        self.plan_id = clean_plan_id(plan_id)
        self.name = clean_name(name)
        self.tagline = clean_tagline(tagline)
        self.prices = clean_prices(prices)
        self.features = clean_features(features)
        self.order = clean_order(order)
        self.active = clean_active(active)
        self.CreateAt = CreateAt or datetime.now(timezone.utc)
        self.UpdateAt = UpdateAt or self.CreateAt

    def json(self):
        return {
            "planId": self.plan_id,
            "name": self.name,
            "tagline": self.tagline,
            "prices": self.prices,
            "features": self.features,
            "order": self.order,
            "active": self.active,
            "CreateAt": self.CreateAt,
            "UpdateAt": self.UpdateAt,
        }

    @staticmethod
    def ensure_indexes():
        """Every plan id is unique."""
        if LalaStorePlan._indexes_ready:
            return
        mongo.db.lala_store_plans.create_index("planId", unique=True)
        LalaStorePlan._indexes_ready = True

    def save(self):
        LalaStorePlan.ensure_indexes()
        try:
            return mongo.db.lala_store_plans.insert_one(self.json())
        except pymongo.errors.DuplicateKeyError:
            raise PlanConflict("A plan with this id already exists")

    @staticmethod
    def _serialize(doc: dict) -> dict:
        doc["_id"] = str(doc["_id"])
        for k, v in doc.items():
            if isinstance(v, datetime):
                doc[k] = v.isoformat()
        doc.setdefault("tagline", "")
        doc.setdefault("prices", {})
        doc.setdefault("features", [])
        doc.setdefault("order", 0)
        doc.setdefault("active", True)
        return doc

    @staticmethod
    def for_page(doc: dict) -> dict:
        """Same shape the Upgrade Plan page already uses."""
        return {
            "id": doc["planId"],
            "name": doc.get("name", ""),
            "tagline": doc.get("tagline", ""),
            "prices": doc.get("prices", {}),
            "features": doc.get("features", []),
        }

    @staticmethod
    def seed_defaults():
        """Save the default plans the first time (only when there are none)."""
        LalaStorePlan.ensure_indexes()
        if mongo.db.lala_store_plans.count_documents({}) > 0:
            return
        now = datetime.now(timezone.utc)
        docs = [
            {**p, "order": i, "active": True, "CreateAt": now, "UpdateAt": now}
            for i, p in enumerate(DEFAULT_PLANS)
        ]
        try:
            mongo.db.lala_store_plans.insert_many(docs, ordered=False)
        except pymongo.errors.BulkWriteError:
            pass  # another request saved them a moment ago

    # ------------------------------------------------------------------ #
    # NEW: fill monthly / yearly-2 on plans that only have yearly-1.
    # Safe to run on every startup. Returns how many plans were touched.
    # ------------------------------------------------------------------ #
    @staticmethod
    def backfill_prices() -> int:
        """
        For every plan that has "yearly-1" but is missing "monthly"
        or "yearly-2", derive those values the same way PricingSettings.tsx
        does, then persist them. This makes the Upgrade button enabled
        for monthly and 2-year tabs, and the backend accepts those priceKeys.
        """
        LalaStorePlan.seed_defaults()
        touched = 0
        now = datetime.now(timezone.utc)
        for doc in mongo.db.lala_store_plans.find({}):
            prices = dict(doc.get("prices") or {})
            y1 = prices.get("yearly-1")
            if not y1 or len(y1) != 2:
                continue
            orig, off = y1[0], y1[1]
            changed = False
            if "monthly" not in prices:
                prices["monthly"] = [round(orig / 12), round(off / 12)]
                changed = True
            if "yearly-2" not in prices:
                prices["yearly-2"] = [orig * 2, off * 2]
                changed = True
            if changed:
                try:
                    cleaned = clean_prices(prices)
                except ValueError:
                    continue
                mongo.db.lala_store_plans.update_one(
                    {"_id": doc["_id"]},
                    {"$set": {"prices": cleaned, "UpdateAt": now}},
                )
                touched += 1
        return touched

    @staticmethod
    def find_all(include_inactive: bool = False):
        LalaStorePlan.seed_defaults()
        query = {} if include_inactive else {"active": {"$ne": False}}
        docs = list(mongo.db.lala_store_plans.find(query, sort=[("order", pymongo.ASCENDING)]))
        return [LalaStorePlan._serialize(d) for d in docs]

    @staticmethod
    def find_by_plan_id(plan_id: str, include_inactive: bool = False):
        LalaStorePlan.seed_defaults()
        query = {"planId": (plan_id or "").strip().lower()}
        if not include_inactive:
            query["active"] = {"$ne": False}
        doc = mongo.db.lala_store_plans.find_one(query)
        return LalaStorePlan._serialize(doc) if doc else None

    @staticmethod
    def update_plan(plan_id: str, data: dict) -> bool:
        """Change only the fields that are sent. Returns False if the plan is not found."""
        changes = {k: v for k, v in dict(data or {}).items() if k in UPDATABLE_FIELDS}
        if not changes:
            return False

        if "name" in changes:
            changes["name"] = clean_name(changes["name"])
        if "tagline" in changes:
            changes["tagline"] = clean_tagline(changes["tagline"])
        if "prices" in changes:
            changes["prices"] = clean_prices(changes["prices"])
        if "features" in changes:
            changes["features"] = clean_features(changes["features"])
        if "order" in changes:
            changes["order"] = clean_order(changes["order"])
        if "active" in changes:
            changes["active"] = clean_active(changes["active"])

        changes["UpdateAt"] = datetime.now(timezone.utc)
        result = mongo.db.lala_store_plans.update_one(
            {"planId": (plan_id or "").strip().lower()}, {"$set": changes}
        )
        return result.matched_count > 0

    @staticmethod
    def delete_plan(plan_id: str) -> bool:
        result = mongo.db.lala_store_plans.delete_one(
            {"planId": (plan_id or "").strip().lower()}
        )
        return result.deleted_count > 0


# ---------------------------------------------------------------------- #
# Upgrade requests
# ---------------------------------------------------------------------- #
# A shop's upgrade requests (one document per request).
#   Pending    the shop pressed "Upgrade to ..." and has not paid yet
#   Active     paid; the plan is running from startAt until endAt
#   Cancelled  not going ahead, or replaced by a newer Active plan

REQUEST_STATUSES = ("Pending", "Active", "Cancelled")


def add_months(d: datetime, months: int) -> datetime:
    """2026-01-31 + 1 month -> 2026-02-28"""
    index = d.month - 1 + months
    year, month = d.year + index // 12, index % 12 + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return d.replace(year=year, month=month, day=day)


class LalaStorePlanRequest:
    _indexes_ready = False

    def __init__(
        self,
        seller_id: str,
        plan_id: str,
        plan_name: str,
        price_key: str,
        original_price,
        amount,
        status: str = "Pending",
        start_at: datetime = None,
        end_at: datetime = None,
        CreateAt: datetime = None,
        UpdateAt: datetime = None,
    ):
        if price_key not in PRICE_KEYS:
            raise ValueError("Choose a valid duration")
        if status not in REQUEST_STATUSES:
            raise ValueError("Invalid status")
        self.seller_id = seller_id
        self.plan_id = plan_id
        self.plan_name = plan_name
        self.price_key = price_key
        self.duration_months = PRICE_KEYS[price_key]
        self.original_price = original_price
        self.amount = amount
        self.status = status
        self.start_at = start_at
        self.end_at = end_at
        self.CreateAt = CreateAt or datetime.now(timezone.utc)
        self.UpdateAt = UpdateAt or self.CreateAt

    def json(self):
        return {
            "sellerId": self.seller_id,
            "planId": self.plan_id,
            "planName": self.plan_name,
            "priceKey": self.price_key,
            "durationMonths": self.duration_months,
            "originalPrice": self.original_price,
            "amount": self.amount,
            "status": self.status,
            "startAt": self.start_at,
            "endAt": self.end_at,
            "CreateAt": self.CreateAt,
            "UpdateAt": self.UpdateAt,
        }

    @staticmethod
    def ensure_indexes():
        """Requests are looked up by shop, newest first."""
        if LalaStorePlanRequest._indexes_ready:
            return
        mongo.db.lala_store_plan_requests.create_index(
            [("sellerId", pymongo.ASCENDING), ("CreateAt", pymongo.DESCENDING)]
        )
        LalaStorePlanRequest._indexes_ready = True

    def save(self):
        LalaStorePlanRequest.ensure_indexes()
        return mongo.db.lala_store_plan_requests.insert_one(self.json())

    @staticmethod
    def _serialize(doc: dict) -> dict:
        doc["_id"] = str(doc["_id"])
        for k, v in doc.items():
            if isinstance(v, datetime):
                doc[k] = v.isoformat()
        doc.setdefault("startAt", None)
        doc.setdefault("endAt", None)
        return doc

    @staticmethod
    def _oid(id_str: str):
        try:
            return ObjectId(id_str)
        except (InvalidId, TypeError):
            return None

    @staticmethod
    def find_by_id(request_id: str):
        oid = LalaStorePlanRequest._oid(request_id)
        if not oid:
            return None
        doc = mongo.db.lala_store_plan_requests.find_one({"_id": oid})
        return LalaStorePlanRequest._serialize(doc) if doc else None

    @staticmethod
    def create_for(seller_id: str, plan_id: str, price_key: str) -> dict:
        """The "Upgrade to ..." button. The price is read from the database,
        never from the browser. Asking again for the same plan and duration
        returns the request that is already waiting."""
        price_key = (price_key or "").strip()
        if price_key not in PRICE_KEYS:
            raise ValueError("Choose a valid duration")

        plan = LalaStorePlan.find_by_plan_id(plan_id)
        if not plan:
            raise ValueError("Plan not found")

        price = (plan.get("prices") or {}).get(price_key)
        if not price or len(price) != 2:
            raise ValueError(
                "This plan is not available for the chosen duration. Please contact us."
            )

        LalaStorePlanRequest.ensure_indexes()
        waiting = mongo.db.lala_store_plan_requests.find_one(
            {
                "sellerId": seller_id,
                "planId": plan["planId"],
                "priceKey": price_key,
                "status": "Pending",
            }
        )
        if waiting:
            return LalaStorePlanRequest._serialize(waiting)

        obj = LalaStorePlanRequest(
            seller_id=seller_id,
            plan_id=plan["planId"],
            plan_name=plan.get("name", ""),
            price_key=price_key,
            original_price=price[0],
            amount=price[1],
        )
        result = obj.save()
        return LalaStorePlanRequest.find_by_id(str(result.inserted_id))

    @staticmethod
    def find_latest(seller_id: str):
        """The newest request of a shop, or None."""
        LalaStorePlanRequest.ensure_indexes()
        doc = mongo.db.lala_store_plan_requests.find_one(
            {"sellerId": seller_id}, sort=[("CreateAt", pymongo.DESCENDING)]
        )
        return LalaStorePlanRequest._serialize(doc) if doc else None

    @staticmethod
    def find_current(seller_id: str):
        """The Active plan of a shop that has not run out yet, or None."""
        LalaStorePlanRequest.ensure_indexes()
        doc = mongo.db.lala_store_plan_requests.find_one(
            {
                "sellerId": seller_id,
                "status": "Active",
                "endAt": {"$gt": datetime.now(timezone.utc)},
            },
            sort=[("CreateAt", pymongo.DESCENDING)],
        )
        return LalaStorePlanRequest._serialize(doc) if doc else None

    @staticmethod
    def set_status(request_id: str, status: str):
        """Use after the payment is received: "Active" starts the plan for its
        duration (an older Active plan of the same shop is closed), "Cancelled"
        stops a request. Returns the saved request, or None when not found."""
        if status not in ("Active", "Cancelled"):
            raise ValueError("Status must be Active or Cancelled")

        oid = LalaStorePlanRequest._oid(request_id)
        if not oid:
            return None
        col = mongo.db.lala_store_plan_requests
        doc = col.find_one({"_id": oid})
        if not doc:
            return None
        if doc.get("status") == status:
            return LalaStorePlanRequest._serialize(doc)

        now = datetime.now(timezone.utc)
        if status == "Active":
            # only one Active plan per shop
            col.update_many(
                {"sellerId": doc["sellerId"], "status": "Active", "_id": {"$ne": oid}},
                {"$set": {"status": "Cancelled", "UpdateAt": now}},
            )
            changes = {
                "status": "Active",
                "startAt": now,
                "endAt": add_months(now, int(doc.get("durationMonths") or 1)),
                "UpdateAt": now,
            }
        else:
            changes = {"status": "Cancelled", "UpdateAt": now}

        col.update_one({"_id": oid}, {"$set": changes})
        return LalaStorePlanRequest.find_by_id(request_id)