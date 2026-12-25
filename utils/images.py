# utils/images.py
"""Images stored as base64 text inside MongoDB, served as normal image URLs.

Shop logos, covers, hero slides and product photos are saved in the database
as "data:image/...;base64,..." strings. Sending those inside every list made
/api/lalastore-shopname/list ~6 MB and /api/lalastore-product/list ~38 MB.

Now:
  * Reads strip the base64 inside MongoDB (STRIP_PRODUCT / STRIP_SHOP), so it
    never crosses the network, and link_images() puts a short URL in its place:
        /api/lalastore-image/<kind>/<id>/<version>/<field path>
    e.g. /api/lalastore-image/product/6650.../a1b2c3d4e5/image
         /api/lalastore-image/shop/6650.../a1b2c3d4e5/hero.slides.0.image
  * GET on that URL (routes/lala_store_image_routes.py) returns the image bytes,
    cached by the browser for a year. <version> changes whenever the record's
    UpdateAt changes, so an edited image gets a new URL.
  * Writes: the frontend sends these URLs back when it saves a record it read.
    resolve_image_urls() (called from utils/request.json_body for every JSON
    body) swaps each URL back for the stored base64, so the database keeps the
    image instead of a link to itself.

The data in MongoDB is not changed by any of this.
"""
import base64
import binascii
import hashlib
import re

from bson import ObjectId
from bson.errors import InvalidId

from utils.database import mongo

IMAGE_ROUTE = "/api/lalastore-image"

# Collections whose images can be served, by the <kind> part of the URL
COLLECTIONS = {
    "product": "lala_store_product",
    "shop": "lala_store_shop",
}

# Placeholder MongoDB puts where a base64 image was (replaced by its URL)
_MARK = "__lala_image__"

_FIELD_PART_RE = re.compile(r"^[A-Za-z0-9_]+$")
_DATA_URI_RE = re.compile(r"^data:(image/[A-Za-z0-9.+-]+);base64,(.*)$", re.S)
_IMAGE_URL_RE = re.compile(
    r"^(?:https?://[^/]+)?" + re.escape(IMAGE_ROUTE)
    + r"/(product|shop)/([0-9a-fA-F]{24})/[A-Za-z0-9]+/([A-Za-z0-9_.]+)$"
)


# ---------------------------------------------------------------------------
# MongoDB expressions: replace base64 strings with _MARK on the server
# ---------------------------------------------------------------------------
def _strip(expr):
    """expr unchanged, or _MARK when it is a "data:image/..." string."""
    return {
        "$cond": [
            {"$eq": [{"$type": expr}, "string"]},
            {"$cond": [{"$eq": [{"$substrCP": [expr, 0, 11]}, "data:image/"]}, _MARK, expr]},
            expr,
        ]
    }


def _strip_slides(expr):
    """[{image, title, ...}] with each slide's image stripped."""
    return {
        "$cond": [
            {"$isArray": expr},
            {
                "$map": {
                    "input": expr,
                    "as": "s",
                    "in": {
                        "$cond": [
                            {"$eq": [{"$type": "$$s"}, "object"]},
                            {"$mergeObjects": ["$$s", {"image": _strip("$$s.image")}]},
                            "$$s",
                        ]
                    },
                }
            },
            expr,
        ]
    }


# $addFields stages for each collection. Any base64 these miss is still
# caught by link_images() after the read; it is just transferred first.
STRIP_PRODUCT = {"image": _strip("$image")}

STRIP_SHOP = {
    "shopLogo": _strip("$shopLogo"),
    # coverPhoto is usually one image, but some shops have a list of them
    "coverPhoto": {
        "$cond": [
            {"$isArray": "$coverPhoto"},
            {"$map": {"input": "$coverPhoto", "as": "c", "in": _strip("$$c")}},
            _strip("$coverPhoto"),
        ]
    },
    "hero": {
        "$cond": [
            {"$isArray": "$hero.slides"},
            {"$mergeObjects": ["$hero", {"slides": _strip_slides("$hero.slides")}]},
            "$hero",
        ]
    },
    "coverSlides": _strip_slides("$coverSlides"),
}


def find_stripped(collection: str, match: dict, strip: dict, sort=None, skip=None, limit=None):
    """Like collection.find(match) but with base64 images left in MongoDB."""
    pipeline = [{"$match": match}]
    if sort:
        pipeline.append({"$sort": dict(sort)})
    if skip:
        pipeline.append({"$skip": skip})
    if limit:
        pipeline.append({"$limit": limit})
    pipeline.append({"$addFields": strip})
    return list(mongo.db[collection].aggregate(pipeline, allowDiskUse=True))


# ---------------------------------------------------------------------------
# Read side: placeholders / base64 -> URLs
# ---------------------------------------------------------------------------
def _version(doc: dict) -> str:
    stamp = doc.get("UpdateAt") or doc.get("CreateAt") or ""
    return hashlib.md5(str(stamp).encode()).hexdigest()[:10]


def link_images(doc: dict, kind: str) -> dict:
    """Replace every image placeholder or base64 string in doc with its URL.
    Call before datetimes are turned into text (the version uses UpdateAt)."""
    base = f"{IMAGE_ROUTE}/{kind}/{doc['_id']}/{_version(doc)}/"

    def walk(value, path):
        if isinstance(value, str):
            if value == _MARK or value.startswith("data:image/"):
                return base + ".".join(path)
            return value
        if isinstance(value, dict):
            for k in list(value):
                if k != "_id":
                    value[k] = walk(value[k], path + [str(k)])
            return value
        if isinstance(value, list):
            for i, item in enumerate(value):
                value[i] = walk(item, path + [str(i)])
            return value
        return value

    return walk(doc, [])


# ---------------------------------------------------------------------------
# Image endpoint: URL -> stored base64
# ---------------------------------------------------------------------------
def _stored_value(kind: str, object_id: str, field_path: str):
    """The raw value stored at field_path, e.g. "hero.slides.0.image"."""
    collection = COLLECTIONS.get(kind)
    parts = field_path.split(".")
    if not collection or not parts or not all(_FIELD_PART_RE.match(p) for p in parts):
        return None
    try:
        oid = ObjectId(object_id)
    except (InvalidId, TypeError):
        return None

    # Fetch only this field. For a list item ("hero.slides.0.image") fetch just
    # that one item with $slice instead of the whole list.
    index_at = next((i for i, p in enumerate(parts) if i > 0 and p.isdigit()), None)
    if index_at is None:
        projection = {"_id": 1, ".".join(parts): 1}
        walk_parts = parts
    else:
        projection = {"_id": 1, ".".join(parts[:index_at]): {"$slice": [int(parts[index_at]), 1]}}
        walk_parts = parts[:index_at] + ["0"] + parts[index_at + 1:]

    value = mongo.db[collection].find_one({"_id": oid}, projection)
    for part in walk_parts:
        if isinstance(value, dict):
            value = value.get(part)
        elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        else:
            return None
    return value


def load_image(kind: str, object_id: str, field_path: str):
    """(bytes, media type) of a stored base64 image, or None."""
    value = _stored_value(kind, object_id, field_path)
    if not isinstance(value, str):
        return None
    m = _DATA_URI_RE.match(value)
    if not m:
        return None
    try:
        return base64.b64decode(m.group(2)), m.group(1).lower()
    except (binascii.Error, ValueError):
        return None


# ---------------------------------------------------------------------------
# Write side: URLs sent back by the frontend -> stored base64
# ---------------------------------------------------------------------------
def resolve_image_urls(value):
    """Swap every image URL in a request body for the base64 it points to.
    URLs that no longer resolve (record deleted) are left as they are."""
    if isinstance(value, str):
        m = _IMAGE_URL_RE.match(value.strip())
        if not m:
            return value
        stored = _stored_value(m.group(1), m.group(2), m.group(3))
        return stored if isinstance(stored, str) and stored.startswith("data:image/") else value
    if isinstance(value, dict):
        return {k: resolve_image_urls(v) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve_image_urls(v) for v in value]
    return value


def has_image_url(value) -> bool:
    """Quick check so most request bodies skip resolve_image_urls()."""
    if isinstance(value, str):
        return IMAGE_ROUTE in value
    if isinstance(value, dict):
        return any(has_image_url(v) for v in value.values())
    if isinstance(value, list):
        return any(has_image_url(v) for v in value)
    return False
