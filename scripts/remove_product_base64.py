"""
Remove the base64 image copies from lala_store_product, now that product
images live in Cloudflare R2.

Only products whose r2Images are set AND whose every R2 file exists are
changed; their image/images become the R2 image URLs (what new saves store).
Products with base64 but no R2 copy are skipped and listed.

Before changing anything, the removed values are written to a backup file
(one JSON line per product: _id, image, images), so they can be restored.

Usage (from the project root):
    python -m scripts.remove_product_base64 --dry-run
    python -m scripts.remove_product_base64 --backup-dir D:/backups
Restore one product from the backup:
    db.lala_store_product.updateOne({_id: ObjectId(id)}, {$set: {image, images}})
"""
import argparse
import json
import os
import sys
from datetime import datetime

from dotenv import load_dotenv

load_dotenv()

from utils.database import mongo  # noqa: E402
from utils.product_images import product_image_urls  # noqa: E402
from scripts.migrate_product_images_to_r2 import existing_keys  # noqa: E402


def is_b64(v):
    return isinstance(v, str) and v.startswith("data:image/")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--backup-dir", default=os.path.join("..", "backups"))
    ap.add_argument("--mongo-uri", default=os.environ.get("STORE_MONGO_URI"))
    args = ap.parse_args()
    if not args.mongo_uri:
        sys.exit("STORE_MONGO_URI is not set.")
    mongo.init(args.mongo_uri)
    col = mongo.db.lala_store_product
    in_r2 = existing_keys()

    query = {"$or": [{"image": {"$regex": "^data:image/"}}, {"images": {"$regex": "^data:image/"}}]}
    todo, skipped = [], []
    for doc in col.find(query, {"image": 1, "images": 1, "r2Images": 1}):
        keys = doc.get("r2Images") or []
        if keys and all(k in in_r2 for k in keys):
            todo.append(doc)
        else:
            skipped.append(str(doc["_id"]))

    print(f"to clean: {len(todo)} | skipped (no complete R2 copy): {len(skipped)}")
    for pid in skipped:
        print("  SKIPPED", pid)
    if args.dry_run or not todo:
        return

    os.makedirs(args.backup_dir, exist_ok=True)
    backup = os.path.join(
        args.backup_dir, f"lala_store_product_base64_{datetime.now():%Y%m%d_%H%M%S}.jsonl"
    )
    with open(backup, "w", encoding="utf-8") as f:
        for doc in todo:
            f.write(json.dumps({"_id": str(doc["_id"]), "image": doc.get("image"),
                                "images": doc.get("images")}) + "\n")
    print(f"backup written: {os.path.abspath(backup)} ({os.path.getsize(backup) / 1e6:.1f} MB)")

    done = 0
    for doc in todo:
        urls = product_image_urls(doc["_id"], doc["r2Images"])
        # r2Images in the filter: if the product was edited meanwhile, leave it
        res = col.update_one(
            {"_id": doc["_id"], "r2Images": doc["r2Images"]},
            {"$set": {"images": urls, "image": urls[0] if urls else ""}},
        )
        done += res.modified_count
    left = col.count_documents(query)
    print(f"cleaned: {done} | products still holding base64: {left}")


if __name__ == "__main__":
    main()
