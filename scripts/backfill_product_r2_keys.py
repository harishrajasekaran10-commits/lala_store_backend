"""
Point products at the images already copied to R2 by
scripts/migrate_product_images_to_r2.py, by setting r2Images on each product.

Only products without r2Images are changed, and only that one field is set:
the base64 in image/images stays in MongoDB as a backup (reads skip it).
Nothing is uploaded or deleted.

Usage (from the project root):
    python -m scripts.backfill_product_r2_keys --dry-run
    python -m scripts.backfill_product_r2_keys
"""
import argparse
import hashlib
import os
import sys

from dotenv import load_dotenv

load_dotenv()

from utils.database import mongo  # noqa: E402
from utils.product_images import is_key  # noqa: E402
from scripts.migrate_product_images_to_r2 import existing_keys, product_images, to_bytes  # noqa: E402


def migrated_keys(doc, in_r2):
    """R2 keys the migration script used for this product's own images, in order."""
    pid, seller = str(doc["_id"]), str(doc.get("sellerId") or "no-seller")
    keys, seen = [], set()
    for suffix, value in product_images(doc):
        if suffix.startswith("v"):
            continue  # variant images are not part of r2Images
        data = to_bytes(value)
        if not data:
            continue
        digest = hashlib.sha256(data).hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        key = f"{seller}/{pid}-{suffix}.webp"
        if key in in_r2 and is_key(key):
            keys.append(key)
    return keys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--mongo-uri", default=os.environ.get("STORE_MONGO_URI"))
    args = ap.parse_args()
    if not args.mongo_uri:
        sys.exit("STORE_MONGO_URI is not set.")
    mongo.init(args.mongo_uri)

    in_r2 = existing_keys()
    col = mongo.db.lala_store_product
    query = {"$or": [{"r2Images": {"$exists": False}}, {"r2Images": {"$size": 0}}]}
    projection = {"sellerId": 1, "image": 1, "images": 1, "variants": 1}

    updated = no_image = missing = 0
    for doc in col.find(query, projection, no_cursor_timeout=True):
        keys = migrated_keys(doc, in_r2)
        has_image = any(to_bytes(v) for s, v in product_images(doc) if not s.startswith("v"))
        if not keys:
            if has_image:
                missing += 1
                print(f"NOT IN R2: product {doc['_id']} (run the migration script first)")
            else:
                no_image += 1
            continue
        if not args.dry_run:
            # Only if still unset, so an edit made meanwhile is never overwritten
            col.update_one({"_id": doc["_id"], **query}, {"$set": {"r2Images": keys}})
        updated += 1

    print(f"\n{'would update' if args.dry_run else 'updated'}: {updated}"
          f" | no images: {no_image} | images not found in R2: {missing}")


if __name__ == "__main__":
    main()
