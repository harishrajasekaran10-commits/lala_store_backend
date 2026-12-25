# utils/product_images.py
"""Product images stored in Cloudflare R2 instead of MongoDB.

Layout in the bucket (one folder per seller):
    <sellerId>/<productId>-<n>.webp          migrated from MongoDB
    <sellerId>/<productId>-<hash>.webp       uploaded after the switch
    <sellerId>/<productId>-v-<hash>.webp     variant images (sent as base64)
    <sellerId>/img-<hash>.webp               files sent to /api/lalastore-product/upload-image

A product document keeps:
    r2Images  ["<sellerId>/<file>.webp", ...]   R2 keys, the source of truth
    image / images                              their URLs (for code that reads
                                                MongoDB directly)
Products migrated by scripts/migrate_product_images_to_r2.py still hold their
old base64 in image/images as a backup; reads skip it when r2Images is set.

URLs keep the shape the frontend and the WhatsApp service already accept
(they only allow /api/lalastore-image/product/<24 hex id>/<version>/<field>):
    product images  /api/lalastore-image/product/<productId>/<keyhash>/r2.<n>
    variant images  /api/lalastore-image/r2/<sellerId>/<file>.webp
Both are served from R2 by the backend (routes/lala_store_image_routes.py and
routes/lala_store_r2_image_routes.py). <keyhash> is derived from the R2 key,
so a URL always shows the same image and can be cached for a year.
"""
import base64
import binascii
import hashlib
import io
import re
import uuid

from bson import ObjectId
from loguru import logger
from PIL import Image, ImageOps

from utils.database import mongo
from utils.images import IMAGE_ROUTE, STRIP_PRODUCT
from utils.r2_storage import r2

try:  # iPhone photos (HEIC/HEIF)
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:  # pragma: no cover
    pass

R2_ROUTE = f"{IMAGE_ROUTE}/r2"
WEBP_QUALITY = 85
MAX_SIDE = 2048                       # px; larger photos are scaled down
MAX_UPLOAD_BYTES = 10 * 1024 * 1024   # per file
MAX_UPLOAD_FILES = 10                 # per request

_DATA_URI_RE = re.compile(r"^data:image/[A-Za-z0-9.+-]+;base64,(.*)$", re.S)
# <sellerId>/<file>.webp - one folder level only, safe characters only
_KEY_RE = re.compile(r"^[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+\.webp$")
_HOST = r"^(?:https?://[^/]+)?"
_R2_URL_RE = re.compile(_HOST + re.escape(R2_ROUTE) + r"/(.+)$")
_PRODUCT_URL_RE = re.compile(
    _HOST + re.escape(IMAGE_ROUTE) + r"/product/([0-9a-fA-F]{24})/([A-Za-z0-9]+)/r2\.(\d+)$"
)
R2_FIELD_RE = re.compile(r"^r2\.(\d+)$")


# ---------------------------------------------------------------------------
# keys <-> URLs
# ---------------------------------------------------------------------------
def is_key(value) -> bool:
    return isinstance(value, str) and bool(_KEY_RE.match(value))


def _key_version(key: str) -> str:
    return hashlib.sha1(key.encode()).hexdigest()[:10]


def key_to_url(key: str) -> str:
    """Generic URL for an R2 key (variant images). Non-keys are returned as-is."""
    return f"{R2_ROUTE}/{key}" if is_key(key) else key


def product_image_urls(product_id, keys) -> list:
    """URLs for a product's r2Images, in the shape the frontend/WhatsApp accept."""
    out = []
    for i, key in enumerate(keys or []):
        if is_key(key):
            out.append(f"{IMAGE_ROUTE}/product/{product_id}/{_key_version(key)}/r2.{i}")
        else:
            out.append(key)  # an external link kept as it was sent
    return out


def _product_keys(product_id) -> list:
    try:
        oid = ObjectId(str(product_id))
    except Exception:  # noqa: BLE001
        return []
    doc = mongo.db.lala_store_product.find_one({"_id": oid}, {"r2Images": 1})
    keys = (doc or {}).get("r2Images")
    return keys if isinstance(keys, list) else []


def product_key_at(product_id, index: int, version: str = None):
    """R2 key behind /api/lalastore-image/product/<id>/<version>/r2.<index>."""
    keys = _product_keys(product_id)
    if not 0 <= index < len(keys) or not is_key(keys[index]):
        return None
    if version and version != _key_version(keys[index]):
        return None  # the product's images changed since this URL was made
    return keys[index]


def url_to_key(value):
    """The R2 key behind one of our image URLs (or a bare key), else None."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if is_key(value):
        return value
    m = _R2_URL_RE.match(value)
    if m:
        return m.group(1) if is_key(m.group(1)) else None
    m = _PRODUCT_URL_RE.match(value)
    if m:
        return product_key_at(m.group(1), int(m.group(3)), m.group(2))
    return None


def image_urls(doc: dict) -> list:
    """Image URLs of a raw product document: R2 first, else what image/images hold."""
    keys = doc.get("r2Images")
    if isinstance(keys, list) and keys:
        return product_image_urls(doc["_id"], keys)
    imgs = doc.get("images")
    if isinstance(imgs, list) and imgs:
        return [i for i in imgs if isinstance(i, str) and i]
    return [doc["image"]] if isinstance(doc.get("image"), str) and doc["image"] else []


# MongoDB $addFields for product reads. When r2Images is set the base64 backup
# stays in the database; otherwise the old base64 stripping applies.
_HAS_R2 = {"$gt": [{"$size": {"$cond": [{"$isArray": "$r2Images"}, "$r2Images", []]}}, 0]}
READ_FIELDS = {
    "image": {"$cond": [_HAS_R2, "$$REMOVE", STRIP_PRODUCT["image"]]},
    "images": {"$cond": [_HAS_R2, "$$REMOVE", "$images"]},
}


def apply_r2_urls(doc: dict) -> dict:
    """Put R2 URLs into image/images of a document read with READ_FIELDS.
    Call while doc["_id"] is still set."""
    keys = doc.pop("r2Images", None)
    if isinstance(keys, list) and keys:
        doc["images"] = product_image_urls(doc["_id"], keys)
        doc["image"] = doc["images"][0]
    return doc


# ---------------------------------------------------------------------------
# read from R2
# ---------------------------------------------------------------------------
def load(key: str):
    """(bytes, media type) of an R2 object, or None when it does not exist."""
    if not is_key(key):
        return None
    try:
        obj = r2.client.get_object(Bucket=r2.bucket, Key=key)
    except r2.client.exceptions.NoSuchKey:
        return None
    return obj["Body"].read(), obj.get("ContentType") or "image/webp"


# ---------------------------------------------------------------------------
# upload / delete
# ---------------------------------------------------------------------------
def _decode_data_uri(value):
    m = _DATA_URI_RE.match(value.strip()) if isinstance(value, str) else None
    if not m:
        return None
    try:
        return base64.b64decode(m.group(1))
    except (binascii.Error, ValueError):
        return None


def to_webp(data: bytes) -> bytes:
    """Any image Pillow can read (JPEG, PNG, GIF, BMP, TIFF, WebP, AVIF, HEIC...)
    -> WebP, rotated upright and at most MAX_SIDE px on its longest side."""
    img = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img)
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA" if "A" in img.getbands() or img.mode == "P" else "RGB")
    if max(img.size) > MAX_SIDE:
        img.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, "WEBP", quality=WEBP_QUALITY, method=6)
    return out.getvalue()


class ImageUploadError(ValueError):
    """The file is not an image that can be stored (message is safe to show)."""


def upload_image_file(seller_id: str, filename: str, data: bytes) -> dict:
    """An uploaded image file -> WebP in <sellerId>/img-<hash>.webp.
    Returns {"key", "url"}; put "url" into the product's images when saving."""
    if not re.fullmatch(r"[0-9a-fA-F]{24}", str(seller_id or "")):
        raise ImageUploadError("A valid sellerId is required")
    if not data:
        raise ImageUploadError(f"{filename}: file is empty")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ImageUploadError(f"{filename}: larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
    try:
        key = _upload(seller_id, "img", data, unique=True)
    except (OSError, ValueError, Image.DecompressionBombError) as e:
        # OSError covers Pillow's "cannot identify image file"
        raise ImageUploadError(f"{filename}: not a supported image ({e.__class__.__name__})") from e
    return {"key": key, "url": key_to_url(key)}


def _upload(folder: str, name: str, data: bytes, unique: bool = False) -> str:
    """unique=False: named by content, so one product never stores the same
    picture twice. unique=True: a random name, so separate uploads of the same
    picture never share (and later delete) one file."""
    webp = to_webp(data)
    tag = uuid.uuid4().hex[:16] if unique else hashlib.sha256(webp).hexdigest()[:12]
    key = f"{folder}/{name}-{tag}.webp"
    r2.upload_bytes(key, webp, "image/webp")
    return key


def _safe_folder(seller_id) -> str:
    folder = re.sub(r"[^A-Za-z0-9_-]", "", str(seller_id or ""))
    return folder or "no-seller"


def store_images(seller_id, product_id, values: list) -> list:
    """Turn the images sent by the frontend into R2 keys.

    data:image/... base64 -> converted to WebP and uploaded
    our R2 URLs / keys     -> kept
    anything else (links)  -> kept as sent
    """
    folder = _safe_folder(seller_id)
    out = []
    for value in values or []:
        if not value:
            continue
        key = url_to_key(value)
        if not key:
            data = _decode_data_uri(value)
            key = _upload(folder, str(product_id), data) if data else str(value)
        if key not in out:
            out.append(key)
    return out


def store_variant_images(seller_id, product_id, variants: list) -> list:
    """Upload base64 variant images; each variant's image becomes its R2 URL."""
    folder = _safe_folder(seller_id)
    for v in variants or []:
        if not isinstance(v, dict):
            continue
        data = _decode_data_uri(v.get("image"))
        if data:
            v["image"] = key_to_url(_upload(folder, f"{product_id}-v", data))
    return variants


def keys_in(doc: dict) -> set:
    """Every R2 key a product document points to (product + variant images)."""
    keys = {k for k in (doc.get("r2Images") or []) if is_key(k)}
    for v in doc.get("variants") or []:
        if isinstance(v, dict):
            m = _R2_URL_RE.match(v.get("image") or "") if isinstance(v.get("image"), str) else None
            if m and is_key(m.group(1)):
                keys.add(m.group(1))
    return keys


def _still_used(key: str) -> bool:
    """True when some product or shop still points to this file (the same
    uploaded URL can be put on more than one product, or on a shop)."""
    url = key_to_url(key)
    if mongo.db.lala_store_product.count_documents(
        {"$or": [{"r2Images": key}, {"variants.image": url}]}, limit=1
    ):
        return True
    return mongo.db.lala_store_shop.count_documents(
        {"$or": [{"shopLogo": url}, {"coverPhoto": url},
                 {"hero.slides.image": url}, {"coverSlides.image": url}]}, limit=1
    ) > 0


def delete_keys(keys, check_usage: bool = True) -> None:
    """Delete R2 files no product uses any more.
    Best effort: a failed delete only leaves an unused file in R2."""
    for key in keys or []:
        if not is_key(key):
            continue
        try:
            if check_usage and _still_used(key):
                continue
            r2.delete(key)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"R2 delete failed for {key}: {e}")
