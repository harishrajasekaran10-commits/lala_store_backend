"""
Move shop images (shopLogo, coverPhoto, hero.slides[].image, coverSlides[].image)
from MongoDB base64 to Cloudflare R2 WebP files in the shop's folder, and store
only their URLs in lala_store_shop (same as new saves do; see utils/shop_images.py).

The original values are written to a backup file first (one JSON line per shop).
A shop edited while this runs is left alone (re-run to pick it up).

Usage (from the project root):
    python -m scripts.migrate_shop_images_to_r2 --dry-run
    python -m scripts.migrate_shop_images_to_r2 --backup-dir D:/backups
"""
import argparse
import json
import os
import sys
from datetime import datetime

from dotenv import load_dotenv

load_dotenv()

from utils.database import mongo  # noqa: E402
from utils import shop_images  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--backup-dir", default=os.path.join("..", "backups"))
    ap.add_argument("--mongo-uri", default=os.environ.get("STORE_MONGO_URI"))
    args = ap.parse_args()
    if not args.mongo_uri:
        sys.exit("STORE_MONGO_URI is not set.")
    mongo.init(args.mongo_uri)
    col = mongo.db.lala_store_shop

    fields = list(shop_images.IMAGE_PROJECTION)
    todo = []
    for doc in col.find({}, {**shop_images.IMAGE_PROJECTION, "UpdateAt": 1, "shop": 1}):
        n = sum(1 for v in shop_images.urls_in(doc) if v.startswith("data:image/"))
        if n:
            todo.append((doc, n))
    print(f"shops with base64 images: {len(todo)} | images: {sum(n for _, n in todo)}")
    for doc, n in todo:
        print(f"  {doc['_id']}  {doc.get('shop', '')!r}: {n}")
    if args.dry_run or not todo:
        return

    os.makedirs(args.backup_dir, exist_ok=True)
    backup = os.path.join(args.backup_dir, f"lala_store_shop_images_{datetime.now():%Y%m%d_%H%M%S}.jsonl")
    with open(backup, "w", encoding="utf-8") as f:
        for doc, _ in todo:
            f.write(json.dumps({"_id": str(doc["_id"]), **{k: doc.get(k) for k in fields if k in doc}},
                               default=str) + "\n")
    print(f"backup written: {os.path.abspath(backup)} ({os.path.getsize(backup) / 1e6:.1f} MB)")

    done = 0
    for doc, _ in todo:
        changes = shop_images.store_images(doc["_id"], {k: doc[k] for k in fields if k in doc})
        res = col.update_one({"_id": doc["_id"], "UpdateAt": doc.get("UpdateAt")}, {"$set": changes})
        if res.modified_count:
            done += 1
        else:  # edited meanwhile: drop the files we just uploaded for it
            shop_images.delete_unused(changes)
            print(f"  SKIPPED (changed meanwhile) {doc['_id']}")
    left = sum(1 for d in col.find({}, shop_images.IMAGE_PROJECTION)
               if any(v.startswith("data:image/") for v in shop_images.urls_in(d)))
    print(f"migrated shops: {done} | shops still holding base64: {left}")


if __name__ == "__main__":
    main()
