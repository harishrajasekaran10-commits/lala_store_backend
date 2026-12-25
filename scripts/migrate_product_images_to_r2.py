"""
Copy product images from MongoDB (lala_store_product) to Cloudflare R2 as WebP.

Each seller gets its own folder in the bucket:
    <sellerId>/<productId>-1.webp
    <sellerId>/<productId>-2.webp
    <sellerId>/<productId>-v<variantIndex>-1.webp   (variant images, if any)

Images can be stored as "data:image/...;base64,..." strings, raw base64 text,
or BSON Binary. `image` is normally a copy of `images[0]`, so identical images
within a product are uploaded once.

MongoDB is only read, never modified. Objects that already exist in R2 are
skipped, so the script can be re-run safely.

Usage (from the project root):
    python -m scripts.migrate_product_images_to_r2 --dry-run
    python -m scripts.migrate_product_images_to_r2
    python -m scripts.migrate_product_images_to_r2 --seller <sellerId>

Needs STORE_MONGO_URI (or --mongo-uri) and the CLOUDFLARE_R2_* settings in .env.
"""
import argparse
import base64
import binascii
import hashlib
import io
import os
import re
import sys

from bson import Binary
from dotenv import load_dotenv
from PIL import Image, ImageOps

load_dotenv()

from utils.database import mongo  # noqa: E402
from utils.r2_storage import r2, R2StorageError  # noqa: E402

_DATA_URI_RE = re.compile(r"^data:image/[A-Za-z0-9.+-]+;base64,(.*)$", re.S)
WEBP_QUALITY = 85


def to_bytes(value):
    """Image bytes from a data URI / base64 string / Binary, or None."""
    if isinstance(value, (bytes, Binary)):
        return bytes(value)
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    # Already a link, nothing to convert. (Not just "/": raw JPEG base64 starts with "/9j/".)
    if value.startswith(("http://", "https://", "/api/")):
        return None
    m = _DATA_URI_RE.match(value)
    payload = m.group(1) if m else value
    try:
        return base64.b64decode(payload, validate=False)
    except (binascii.Error, ValueError):
        return None


def to_webp(data):
    """Convert image bytes to WebP bytes."""
    img = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img)  # keep phone photos the right way up
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA" if "A" in img.getbands() or img.mode == "P" else "RGB")
    out = io.BytesIO()
    img.save(out, "WEBP", quality=WEBP_QUALITY, method=6)
    return out.getvalue()


def product_images(doc):
    """[(suffix, raw value)] for every image in a product, in display order."""
    items = []
    images = doc.get("images") if isinstance(doc.get("images"), list) else []
    if doc.get("image") and doc.get("image") not in images:
        items.append(doc["image"])
    items.extend(images)
    found = [(f"{n}", v) for n, v in enumerate(items, 1)]

    for vi, variant in enumerate(doc.get("variants") or [], 1):
        if not isinstance(variant, dict):
            continue
        v_items = []
        if variant.get("image"):
            v_items.append(variant["image"])
        if isinstance(variant.get("images"), list):
            v_items.extend(variant["images"])
        found.extend((f"v{vi}-{n}", v) for n, v in enumerate(v_items, 1))
    return found


def existing_keys():
    keys, token = set(), None
    while True:
        kw = {"Bucket": r2.bucket}
        if token:
            kw["ContinuationToken"] = token
        resp = r2.client.list_objects_v2(**kw)
        keys.update(o["Key"] for o in resp.get("Contents", []))
        if not resp.get("IsTruncated"):
            return keys
        token = resp["NextContinuationToken"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="convert but do not upload")
    ap.add_argument("--seller", help="only this sellerId")
    ap.add_argument("--mongo-uri", default=os.environ.get("STORE_MONGO_URI"))
    args = ap.parse_args()

    if not args.mongo_uri:
        sys.exit("STORE_MONGO_URI is not set (add it to .env or pass --mongo-uri).")
    mongo.init(args.mongo_uri)

    query = {"sellerId": args.seller} if args.seller else {}
    projection = {"sellerId": 1, "image": 1, "images": 1, "variants": 1}
    already = existing_keys()

    stats = {"products": 0, "uploaded": 0, "skipped_existing": 0, "no_image": 0, "failed": 0,
             "bytes_before": 0, "bytes_after": 0}

    for doc in mongo.db.lala_store_product.find(query, projection, no_cursor_timeout=True):
        stats["products"] += 1
        pid = str(doc["_id"])
        seller = str(doc.get("sellerId") or "no-seller")
        seen = set()
        any_image = False

        for suffix, value in product_images(doc):
            data = to_bytes(value)
            if not data:
                continue
            digest = hashlib.sha256(data).hexdigest()
            if digest in seen:
                continue
            seen.add(digest)
            any_image = True

            key = f"{seller}/{pid}-{suffix}.webp"
            if key in already:
                stats["skipped_existing"] += 1
                continue
            try:
                webp = to_webp(data)
                if not args.dry_run:
                    r2.upload_bytes(key, webp, "image/webp")
                stats["uploaded"] += 1
                stats["bytes_before"] += len(data)
                stats["bytes_after"] += len(webp)
                print(f"{'[dry-run] ' if args.dry_run else ''}{key}  {len(data)//1024} KB -> {len(webp)//1024} KB")
            except (OSError, R2StorageError) as e:
                stats["failed"] += 1
                print(f"FAILED {key}: {e}")

        if not any_image:
            stats["no_image"] += 1

    mb = lambda b: round(b / 1e6, 2)  # noqa: E731
    print("\n--- summary ---")
    print(f"products scanned:     {stats['products']}")
    print(f"products w/o images:  {stats['no_image']}")
    print(f"images {'converted' if args.dry_run else 'uploaded'}:      {stats['uploaded']}"
          f"  ({mb(stats['bytes_before'])} MB -> {mb(stats['bytes_after'])} MB WebP)")
    print(f"already in R2:        {stats['skipped_existing']}")
    print(f"failed:               {stats['failed']}")


if __name__ == "__main__":
    main()
