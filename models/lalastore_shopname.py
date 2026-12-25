import re
import base64
from utils.database import mongo
from utils.images import STRIP_SHOP, find_stripped, link_images
from utils import product_images, shop_images
from datetime import datetime, timezone, timedelta
import pymongo
from bson import ObjectId
from bson.errors import InvalidId


# Profile templates a shop owner can choose (must match SHOP_TEMPLATES in the frontend)
ALLOWED_TEMPLATES = {
    "classic", "grocery", "boutique", "electronics", "bakery", "wellness",
    "centered", "hero", "split", "minimal", "Organic", "toy", "gift", "jewellery", "woods", "atelier", "fashion", "sweets", "cafe", "books", "footwear", "restaurant", "perfume", "saree", "dryfruits", "ariwork"
}

# No theme saved: the frontend picks one from the shop's name / category
DEFAULT_TEMPLATE = ""

PRODUCT_TYPES = {"Physical", "Digital"}

# Free trial given to every new shop
TRIAL_DAYS = 7

# Every new shop starts on the "Basic" plan (this is the free trial plan)
DEFAULT_PAYMENT_PLAN = "Basic"


def _as_utc(v):
    """Mongo may return naive datetimes (they are UTC). Make them aware."""
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    return None


# Shop status set by the admin panel. Blocked shops are hidden from sellers and buyers.
# Shops with no status saved count as Approved.
SHOP_STATUSES = {"Pending", "Approved", "Blocked"}

# Store links that can never be used (they are app pages)
RESERVED_SLUGS = {"home", "shop", "shops", "sell", "dashboard", "cart", "orders", "product", "api", "login"}

SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
MOBILE_RE = re.compile(r"^[6-9]\d{9}$")
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
PINCODE_RE = re.compile(r"^\d{6}$")

# Fields a shop owner is allowed to change through the update route
# (mobile and the store link can't be changed here; email CAN be changed)
# NOTE: the trial fields and paymentPlan are NOT here, so a seller can never change them.
UPDATABLE_FIELDS = {
    "shop", "owner", "city", "pincode", "about",
    "coverPhoto", "shopLogo", "template",
    "category", "productType", "email",
    "hero",
    "status",
    "slug",
}

# Keys stored inside shop["systemPreference"] (System Preference page).
# Values that already live on the shop itself are NOT repeated here:
#   storeName -> shop, storeEmail -> email, city -> city,
#   about -> about, pincode -> pincode,
#   logo -> shopLogo, cover -> coverPhoto
SYSTEM_PREFERENCE_FIELDS = {
    "businessName", "businessCategory",
    "phonePrefix", "phone",
    "whatsappPrefix", "whatsapp",
    "country", "state", "timezone", "language", "currency",
    "address", "deliveryTime", "minOrderAmount", "fssai",
    "icon", "coverNeeded",
    "latitude", "longitude",

}


class ShopConflict(ValueError):
    """Something already exists (mobile, email or store link). Route returns 409."""


def to_slug(name: str) -> str:
    """'Navven Textile!' -> 'navven-textile' (same rule as the frontend)"""
    return re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")


class LalaStoreShopName:
    _indexes_ready = False

    def __init__(
        self,
        mobile: str,
        shop: str,
        owner: str,
        city: str,
        cover_photo: str = "",
        shop_logo: str = "",
        about: str = "",
        template: str = DEFAULT_TEMPLATE,
        email: str = "",
        pincode: str = "",
        category: str = "",
        product_type: str = "Physical",
        slug: str = "",
        CreateAt: datetime = None,
        UpdateAt: datetime = None,
    ):
        self.mobile = mobile
        self.email = email
        self.shop = shop
        self.owner = owner
        self.city = city
        self.pincode = pincode
        self.category = category
        self.product_type = product_type
        self.slug = slug
        self.cover_photo = cover_photo
        self.shop_logo = shop_logo
        self.about = about
        self.template = template if template in ALLOWED_TEMPLATES else DEFAULT_TEMPLATE
        self.CreateAt = CreateAt or datetime.now(timezone.utc)
        self.UpdateAt = UpdateAt
        # 7 day free trial (saved in the DB as trial_start_date / is_trial_active / subscription_status)
        self.trial_start_date = datetime.now(timezone.utc)
        self.is_trial_active = True
        self.subscription_status = "trial"
        # The free trial runs on the "Basic" plan
        self.payment_plan = DEFAULT_PAYMENT_PLAN

    def json(self):
        return {
            "mobile": self.mobile,
            "email": self.email,
            "shop": self.shop,
            "owner": self.owner,
            "city": self.city,
            "pincode": self.pincode,
            "category": self.category,
            "productType": self.product_type,
            "slug": self.slug,
            "coverPhoto": self.cover_photo,
            "shopLogo": self.shop_logo,
            "about": self.about,
            "template": self.template,
            "CreateAt": self.CreateAt,
            "UpdateAt": self.UpdateAt,
            "trial_start_date": self.trial_start_date,
            "is_trial_active": self.is_trial_active,
            "subscription_status": self.subscription_status,
            "paymentPlan": self.payment_plan,
        }

    @staticmethod
    def ensure_indexes():
        """Every store link (slug) is unique. Shops with no slug yet are ignored."""
        if LalaStoreShopName._indexes_ready:
            return
        mongo.db.lala_store_shop.create_index(
            "slug", unique=True,
            partialFilterExpression={"slug": {"$gt": ""}},
        )
        LalaStoreShopName._indexes_ready = True

    def save(self):
        LalaStoreShopName.ensure_indexes()
        # Logo / cover go to Cloudflare R2 in the shop's folder; only URLs are stored
        doc = self.json()
        doc["_id"] = ObjectId()
        shop_images.store_images(doc["_id"], doc)
        try:
            return mongo.db.lala_store_shop.insert_one(doc)
        except Exception:
            shop_images.delete_unused(doc)  # e.g. store link taken a moment ago
            raise

    # ------------------------------------------------------------------ #
    # 7 day free trial
    # ------------------------------------------------------------------ #
    @staticmethod
    def refresh_trial(doc: dict) -> dict:
        """Raw Mongo doc in. When the 7 days are over, saves
        is_trial_active=False + subscription_status="expired" in the DB.
        Shops without trial fields (old shops) and shops that already moved
        to a paid plan are left alone."""
        start = _as_utc(doc.get("trial_start_date"))
        if not start or not doc.get("is_trial_active"):
            return doc
        if doc.get("subscription_status") != "trial":
            return doc
        if datetime.now(timezone.utc) >= start + timedelta(days=TRIAL_DAYS):
            mongo.db.lala_store_shop.update_one(
                {"_id": doc["_id"], "is_trial_active": True, "subscription_status": "trial"},
                {"$set": {"is_trial_active": False, "subscription_status": "expired"}},
            )
            doc["is_trial_active"] = False
            doc["subscription_status"] = "expired"
        return doc

    @staticmethod
    def expire_trials():
        """Flip every finished trial in ONE query (used by the admin / list call)."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=TRIAL_DAYS)
        mongo.db.lala_store_shop.update_many(
            {
                "is_trial_active": True,
                "subscription_status": "trial",
                "trial_start_date": {"$lte": cutoff},
            },
            {"$set": {"is_trial_active": False, "subscription_status": "expired"}},
        )

    @staticmethod
    def trial_payload(doc: dict) -> dict:
        """Trial details sent to the frontend."""
        start = _as_utc(doc.get("trial_start_date"))
        if not start:
            return {"hasTrial": False}
        end = start + timedelta(days=TRIAL_DAYS)
        left_seconds = (end - datetime.now(timezone.utc)).total_seconds()
        active = bool(doc.get("is_trial_active"))
        # pending days, rounded up (6.2 days left -> 7)
        days_left = -(-int(left_seconds) // 86400) if (active and left_seconds > 0) else 0
        return {
            "hasTrial": True,
            "isTrialActive": active,
            "subscriptionStatus": doc.get("subscription_status") or "",
            "trialStartDate": start.isoformat(),
            "trialEndDate": end.isoformat(),
            "trialDays": TRIAL_DAYS,
            "daysLeft": days_left,
        }

    @staticmethod
    def _serialize(doc: dict) -> dict:
        # trial info (only for shops that have a trial); must run before dates become text
        trial = LalaStoreShopName.trial_payload(doc)
        if trial.get("hasTrial"):
            doc.update({k: v for k, v in trial.items() if k != "hasTrial"})

        doc["_id"] = str(doc["_id"])
        # base64 logo / cover / hero images -> /api/lalastore-image/... URLs
        # (before the dates below become text: the URL version uses UpdateAt)
        link_images(doc, "shop")
        for k, v in doc.items():
            if isinstance(v, datetime):
                doc[k] = v.isoformat()
        # Old shops may still have a saved password hash. Never send it out.
        doc.pop("passwordHash", None)
        # shops created before these fields existed
        doc.setdefault("template", DEFAULT_TEMPLATE)
        doc.setdefault("about", "")
        doc.setdefault("email", "")
        doc.setdefault("pincode", "")
        doc.setdefault("category", "")
        doc.setdefault("productType", "Physical")
        doc.setdefault("systemPreference", {})
        if not doc.get("slug"):
            doc["slug"] = to_slug(doc.get("shop", ""))
        return doc

    @staticmethod
    def _oid(id_str: str):
        try:
            return ObjectId(id_str)
        except (InvalidId, TypeError):
            return None

    @staticmethod
    def _clean_preference(pref) -> dict:
        """Keep only known System Preference keys; values saved as trimmed text."""
        if not isinstance(pref, dict):
            raise ValueError("Invalid system preference")
        clean = {}
        for k, v in pref.items():
            if k not in SYSTEM_PREFERENCE_FIELDS:
                continue
            if k == "coverNeeded":
                clean[k] = bool(v)
            elif k in ("latitude", "longitude"):        
                try:
                    fv = float(str(v).strip())
                    if k == "latitude" and not (-90 <= fv <= 90):
                        raise ValueError()
                    if k == "longitude" and not (-180 <= fv <= 180):
                        raise ValueError()
                    clean[k] = fv                         
                except (ValueError, TypeError):
                    continue                              
            else:
                clean[k] = "" if v is None else str(v).strip()
        return clean

    @staticmethod
    def _find_one(match: dict, include_blocked: bool = False):
        """One shop, with its base64 images left in MongoDB (see utils/images.py).
        A Blocked shop is hidden (returns None) unless include_blocked=True."""
        docs = find_stripped("lala_store_shop", match, STRIP_SHOP, limit=1)
        if not docs:
            return None
        if not include_blocked and docs[0].get("status") == "Blocked":
            return None
        LalaStoreShopName.refresh_trial(docs[0])
        return LalaStoreShopName._serialize(docs[0])

    @staticmethod
    def find_by_mobile(mobile: str, include_blocked: bool = False):
        return LalaStoreShopName._find_one(
            {"mobile": (mobile or "").strip()}, include_blocked
        )

    @staticmethod
    def is_blocked_mobile(mobile: str) -> bool:
        """True when a shop with this mobile exists AND the admin blocked it."""
        mobile = (mobile or "").strip()
        if not mobile:
            return False
        doc = mongo.db.lala_store_shop.find_one({"mobile": mobile}, {"status": 1})
        return bool(doc and doc.get("status") == "Blocked")

    @staticmethod
    def find_by_email(email: str):
        return LalaStoreShopName._find_one({"email": (email or "").strip().lower()})

    @staticmethod
    def find_by_id(shopname_id: str, include_blocked: bool = False):
        oid = LalaStoreShopName._oid(shopname_id)
        if not oid:
            return None
        return LalaStoreShopName._find_one({"_id": oid}, include_blocked)

    @staticmethod
    def find_by_slug(slug: str):
        """Shop for a store link, e.g. 'harithsree' (used by subdomains)."""
        slug = (slug or "").strip().lower()
        if not slug or not SLUG_RE.match(slug):
            return None
        shop = LalaStoreShopName._find_one({"slug": slug})
        if shop:
            return shop
        # Older shops have no saved slug: their link is built from the shop name.
        # Read only the names to find it, then load that one shop.
        old = mongo.db.lala_store_shop.find(
            {"$or": [{"slug": {"$exists": False}}, {"slug": ""}]},
            {"shop": 1},
        )
        match = next((d for d in old if to_slug(d.get("shop", "")) == slug), None)
        return LalaStoreShopName._find_one({"_id": match["_id"]}) if match else None

    @staticmethod
    def find_all(include_blocked: bool = False):
        """All shops. Blocked shops are left out unless include_blocked=True
        (only the admin panel asks for them, so it can unblock).
        Shops with no status saved are included (they count as Approved)."""
        LalaStoreShopName.expire_trials()  # finished trials -> is_trial_active=False
        match = {} if include_blocked else {"status": {"$ne": "Blocked"}}
        docs = find_stripped("lala_store_shop", match, STRIP_SHOP, sort=[("CreateAt", pymongo.DESCENDING)])
        return [LalaStoreShopName._serialize(d) for d in docs]

    # ------------------------------------------------------------------ #
    # Store link (slug)
    # ------------------------------------------------------------------ #
    @staticmethod
    def slug_taken(slug: str) -> bool:
        col = mongo.db.lala_store_shop
        if col.find_one({"slug": slug}, {"_id": 1}):
            return True
        # Older shops have no saved slug: their link is built from the shop name
        old = col.find(
            {"$or": [{"slug": {"$exists": False}}, {"slug": ""}]},
            {"shop": 1},
        )
        return any(to_slug(d.get("shop", "")) == slug for d in old)

    @staticmethod
    def check_slug(slug: str):
        """Returns (available: bool, message: str)"""
        slug = (slug or "").strip().lower()
        if len(slug) < 3 or not SLUG_RE.match(slug):
            return False, "Use at least 3 letters, numbers or hyphens"
        if slug in RESERVED_SLUGS:
            return False, "This name is not allowed"
        if LalaStoreShopName.slug_taken(slug):
            return False, "This store link is already taken"
        return True, "Available"

    # ------------------------------------------------------------------ #
    # Register (the mobile is verified by OTP in the route before this runs)
    # ------------------------------------------------------------------ #
    @staticmethod
    def register(mobile, shop, owner, city, cover_photo="", shop_logo="",
                 about="", template=DEFAULT_TEMPLATE, email="", pincode="",
                 category="", product_type="Physical", slug=""):
        mobile = (mobile or "").strip()
        email = (email or "").strip().lower()
        shop = (shop or "").strip()
        owner = (owner or "").strip()
        city = (city or "").strip()
        pincode = (pincode or "").strip()
        category = (category or "").strip()
        product_type = product_type if product_type in PRODUCT_TYPES else "Physical"

        if not mobile or not shop or not owner or not city:
            raise ValueError("Missing required field(s)")
        if not MOBILE_RE.match(mobile):
            raise ValueError("Enter a valid 10 digit mobile number")
        if email and not EMAIL_RE.match(email):
            raise ValueError("Enter a valid email address")
        if not PINCODE_RE.match(pincode):
            raise ValueError("Enter a valid 6 digit pincode")
        if not category:
            raise ValueError("Choose a store category")

        col = mongo.db.lala_store_shop
        if col.find_one({"mobile": mobile}):
            raise ShopConflict("A shop is already registered with this mobile number")
        if email and col.find_one({"email": email}):
            raise ShopConflict("A shop is already registered with this email")

        slug = (slug or "").strip().lower()
        if not slug:
            raise ValueError("Enter your store link")
        available, message = LalaStoreShopName.check_slug(slug)
        if not available:
            if message == "This store link is already taken":
                raise ShopConflict(message)
            raise ValueError(message)

        obj = LalaStoreShopName(
            mobile=mobile, email=email,
            shop=shop, owner=owner, city=city, pincode=pincode,
            category=category, product_type=product_type, slug=slug,
            cover_photo=cover_photo, shop_logo=shop_logo,
            about=about, template=template,
        )
        try:
            result = obj.save()
        except pymongo.errors.DuplicateKeyError:
            # someone took the same link a moment ago
            raise ShopConflict("This store link is already taken")
        return LalaStoreShopName.find_by_id(str(result.inserted_id))

    @staticmethod
    def update_shopname(shopname_id: str, data: dict) -> bool:
        oid = LalaStoreShopName._oid(shopname_id)
        if not oid:
            return False

        # Only known profile fields are saved (mobile / slug / _id can't be set directly)
        changes = {k: v for k, v in dict(data).items() if k in UPDATABLE_FIELDS}

        if "slug" in changes:
            slug = str(changes["slug"] or "").strip().lower()

            if len(slug) < 3 or not SLUG_RE.match(slug):
                raise ValueError(
                    "Use at least 3 letters, numbers or hyphens"
                )

            if slug in RESERVED_SLUGS:
                raise ValueError("This store link is not allowed")

            col = mongo.db.lala_store_shop

            # Check other shops with saved slugs
            existing = col.find_one(
                {"slug": slug, "_id": {"$ne": oid}},
                {"_id": 1}
            )

            if existing:
                raise ShopConflict("This store link is already taken")

            # Check legacy shops without saved slugs
            old_shops = col.find(
                {
                    "$or": [
                        {"slug": {"$exists": False}},
                        {"slug": ""}
                    ],
                    "_id": {"$ne": oid}
                },
                {"shop": 1}
            )

            if any(
                to_slug(doc.get("shop", "")) == slug
                for doc in old_shops
            ):
                raise ShopConflict("This store link is already taken")

            changes["slug"] = slug

        # Validate per-image hero configuration.
        # Expected format:
        # {
        #     "slides": [
        #         {"image": "data:image/webp;base64,...",
        #          "eyebrow": "...", "title": "..."}
        #     ]
        # }
        if "hero" in changes:
            hero = changes["hero"]

            # None or an empty slides list restores the theme defaults.
            if hero is None:
                changes["hero"] = None
            else:
                if not isinstance(hero, dict):
                    raise ValueError("Invalid hero configuration")

                slides = hero.get("slides", [])
                if not isinstance(slides, list):
                    raise ValueError("Hero slides must be a list")

                if len(slides) > 4:
                    raise ValueError("You can upload a maximum of 4 hero images")

                validated_slides = []
                total_image_size = 0
                allowed_image_prefixes = (
                    "data:image/webp;base64,",
                    "data:image/jpeg;base64,",
                    "data:image/png;base64,",
                )

                for index, slide in enumerate(slides, start=1):
                    if not isinstance(slide, dict):
                        raise ValueError(f"Invalid hero slide at position {index}")

                    image = slide.get("image", "")
                    eyebrow = slide.get("eyebrow", "")
                    title = slide.get("title", "")

                    if not isinstance(eyebrow, str) or not isinstance(title, str):
                        raise ValueError(
                            f"Hero eyebrow and title must be text (slide {index})"
                        )

                    # An image already in Cloudflare R2 (the URL we sent out)
                    r2_key = product_images.url_to_key(image) if isinstance(image, str) else None
                    if r2_key:
                        validated_slides.append({
                            "image": product_images.key_to_url(r2_key),
                            "eyebrow": eyebrow.strip(),
                            "title": title.strip(),
                        })
                        continue

                    if not isinstance(image, str) or not image.startswith(allowed_image_prefixes):
                        raise ValueError(
                            f"Invalid image format in hero slide {index}"
                        )

                    try:
                        encoded_image = image.split(",", 1)[1]
                        decoded_image = base64.b64decode(
                            encoded_image,
                            validate=True
                        )
                    except (ValueError, TypeError):
                        raise ValueError(
                            f"Invalid Base64 image in hero slide {index}"
                        )

                    if not decoded_image:
                        raise ValueError(f"Hero image {index} is empty")

                    total_image_size += len(image)

                    validated_slides.append({
                        "image": image,
                        "eyebrow": eyebrow.strip(),
                        "title": title.strip(),
                    })

                # Leave room for the rest of the JSON request under the
                # application's 10 MB request-body limit.
                if total_image_size > 7 * 1024 * 1024:
                    raise ValueError(
                        "Total hero image data must not exceed 7 MB"
                    )

                changes["hero"] = {
                    "slides": validated_slides
                }

        if "template" in changes and changes["template"] not in ALLOWED_TEMPLATES | {DEFAULT_TEMPLATE}:
            raise ValueError("Invalid template")
        if "productType" in changes and changes["productType"] not in PRODUCT_TYPES:
            raise ValueError("Invalid product type")
        if "status" in changes and changes["status"] not in SHOP_STATUSES:
            raise ValueError("Invalid status")
        if changes.get("pincode") and not PINCODE_RE.match(str(changes["pincode"])):
            raise ValueError("Enter a valid 6 digit pincode")
        if changes.get("email"):
            email = str(changes["email"]).strip().lower()
            if not EMAIL_RE.match(email):
                raise ValueError("Enter a valid email address")
            # Make sure no other shop already uses this email
            existing = mongo.db.lala_store_shop.find_one(
                {"email": email, "_id": {"$ne": oid}}, {"_id": 1}
            )
            if existing:
                raise ShopConflict("A shop is already registered with this email")
            changes["email"] = email

        if not changes:
            return False

        changes["UpdateAt"] = datetime.now(timezone.utc)
        return LalaStoreShopName._set_with_images(oid, changes)

    @staticmethod
    def _set_with_images(oid, changes: dict) -> bool:
        """$set changes; base64 images in them go to Cloudflare R2 first
        (only the URL is stored) and replaced R2 files are deleted after."""
        col = mongo.db.lala_store_shop
        old = None
        if any(k in changes for k in shop_images.IMAGE_PROJECTION):
            old = col.find_one({"_id": oid}, shop_images.IMAGE_PROJECTION)
            if not old:
                return False
            shop_images.store_images(oid, changes)
        result = col.update_one({"_id": oid}, {"$set": changes})
        if old and result.matched_count:
            new = {**old, **{k: v for k, v in changes.items() if k in shop_images.IMAGE_PROJECTION}}
            shop_images.delete_unused(old, new)
        return result.matched_count > 0

    @staticmethod
    def save_system_preference(shopname_id: str, data: dict):
        """Save the whole System Preference page in ONE database write.
        Shared values go to the shop fields (shop, email, city, about, pincode,
        shopLogo, coverPhoto); everything else goes to systemPreference.
        Nothing is stored twice.
        Returns the saved shop (dict) or None when the shop does not exist."""
        oid = LalaStoreShopName._oid(shopname_id)
        if not oid:
            return None
        col = mongo.db.lala_store_shop
        if not col.find_one({"_id": oid}, {"_id": 1}):
            return None

        data = dict(data or {})
        changes = {"systemPreference": LalaStoreShopName._clean_preference(data)}

        shop = str(data.get("shop") or data.get("storeName") or "").strip()
        if shop:
            changes["shop"] = shop
        city = str(data.get("city") or "").strip()
        if city:
            changes["city"] = city

        # About your shop: same field the shop profile page / footer use.
        # An empty value is allowed (the owner can clear it).
        if "about" in data:
            changes["about"] = str(data.get("about") or "").strip()

        # Pincode: same field filled in at sign up. Must be 6 digits.
        if "pincode" in data:
            pincode = str(data.get("pincode") or "").strip()
            if pincode:
                if not PINCODE_RE.match(pincode):
                    raise ValueError("Enter a valid 6 digit pincode")
                changes["pincode"] = pincode

        email = str(data.get("storeEmail") or data.get("email") or "").strip().lower()
        if email:
            if not EMAIL_RE.match(email):
                raise ValueError("Enter a valid email address")
            if col.find_one({"email": email, "_id": {"$ne": oid}}, {"_id": 1}):
                raise ShopConflict("A shop is already registered with this email")
            changes["email"] = email
        if "logo" in data:
            changes["shopLogo"] = data.get("logo") or ""
        if "cover" in data:
            changes["coverPhoto"] = data.get("cover") or ""

        changes["UpdateAt"] = datetime.now(timezone.utc)
        LalaStoreShopName._set_with_images(oid, changes)
        return LalaStoreShopName.find_by_id(shopname_id)

    @staticmethod
    def delete_shopname(shopname_id: str) -> bool:
        oid = LalaStoreShopName._oid(shopname_id)
        if not oid:
            return False
        doc = mongo.db.lala_store_shop.find_one_and_delete(
            {"_id": oid}, projection=shop_images.IMAGE_PROJECTION
        )
        if not doc:
            return False
        # Its images in Cloudflare R2 go too
        shop_images.delete_unused(doc)
        return True

class LalaStoreShopAdmin:

    @staticmethod
    def shops_page(offset: int = 0, limit: int = 10, search: str = "", status: str = "All"):
        # finished trials -> is_trial_active=False (one query)
        LalaStoreShopName.expire_trials()

        match_condition: dict = {}

        if status == "Approved":
            match_condition["$or"] = [
                {"status": "Approved"},
                {"status": {"$exists": False}},
                {"status": ""},
            ]
        elif status in ("Pending", "Blocked"):
            match_condition["status"] = status

        if search:
            rx = {"$regex": re.escape(search), "$options": "i"}
            match_condition["$and"] = [{
                "$or": [
                    {"shop": rx}, {"owner": rx}, {"city": rx},
                    {"mobile": rx}, {"slug": rx}, {"paymentPlan": rx},
                ]
            }]

        col = mongo.db.lala_store_shop
        total_count = col.count_documents(match_condition)

        # Heavy fields the table does not need (base64 images, hero slides, tokens)
        light = {
            "hero": 0, "shopLogo": 0, "coverPhoto": 0,
            "fcmToken": 0, "systemPreference": 0, "passwordHash": 0,
        }

        shops = list(
            col.find(match_condition, light)
            .sort([("CreateAt", -1), ("_id", -1)])
            .skip(offset).limit(limit)
        )
        if not shops:
            return [], total_count

        ids = [str(s["_id"]) for s in shops]

        def counts(collection):
            rows = mongo.db[collection].aggregate([
                {"$match": {"sellerId": {"$in": ids}}},
                {"$group": {"_id": "$sellerId", "n": {"$sum": 1}}},
            ])
            return {r["_id"]: r["n"] for r in rows}

        pc = counts("lala_store_product")
        oc = counts("lala_store_order")
        for s in shops:
            sid = str(s["_id"])
            s["productCount"] = pc.get(sid, 0)
            s["orderCount"] = oc.get(sid, 0)

        return shops, total_count