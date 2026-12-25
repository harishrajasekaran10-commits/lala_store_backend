"""
Upload the frontend's static images (lala-store-frnd/public) to Cloudflare R2,
under assets/ with the same paths:
    public/logo.webp               -> assets/logo.webp
    public/images/woods/a.webp     -> assets/images/woods/a.webp

The frontend then loads them from NEXT_PUBLIC_ASSET_URL (e.g.
https://pub-<id>.r2.dev/assets); see lala-store-frnd/src/lib/asset.ts.
Only images are uploaded; sitemaps, robots.txt, llms.txt and .well-known
must stay on the site's own domain. Files already in R2 with the same
content are skipped, so re-run it after adding or changing images.

Usage (from the backend project root):
    python -m scripts.upload_frontend_assets --dry-run
    python -m scripts.upload_frontend_assets --public-dir ../lala-store-frnd/public
"""
import argparse
import hashlib
import os

from dotenv import load_dotenv

load_dotenv()

from utils.r2_storage import r2  # noqa: E402

PREFIX = "assets/"
TYPES = {
    ".webp": "image/webp", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".png": "image/png", ".gif": "image/gif", ".svg": "image/svg+xml",
    ".ico": "image/x-icon", ".avif": "image/avif",
}
# File names are not versioned, so keep browser caching moderate (7 days)
CACHE = "public, max-age=604800"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--public-dir", default=os.path.join("..", "lala-store-frnd", "public"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    existing = {}
    paginator = r2.client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=r2.bucket, Prefix=PREFIX):
        for o in page.get("Contents", []):
            existing[o["Key"]] = o["ETag"].strip('"')

    uploaded = skipped = 0
    for root, _, files in os.walk(args.public_dir):
        for name in sorted(files):
            ext = os.path.splitext(name)[1].lower()
            if ext not in TYPES:
                continue
            path = os.path.join(root, name)
            rel = os.path.relpath(path, args.public_dir).replace(os.sep, "/")
            key = PREFIX + rel
            data = open(path, "rb").read()
            if existing.get(key) == hashlib.md5(data).hexdigest():
                skipped += 1
                continue
            if not args.dry_run:
                r2.client.put_object(Bucket=r2.bucket, Key=key, Body=data,
                                     ContentType=TYPES[ext], CacheControl=CACHE)
            uploaded += 1
            print(f"{'[dry-run] ' if args.dry_run else ''}{key}  {len(data) // 1024} KB")
    print(f"\nuploaded: {uploaded} | unchanged (skipped): {skipped}")


if __name__ == "__main__":
    main()
