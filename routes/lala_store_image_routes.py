# routes/lala_store_image_routes.py
# Shop and product images stored as base64 in MongoDB, served as image files.
# The URLs are created by utils/images.link_images() in API responses:
#   GET /api/lalastore-image/product/<id>/<version>/image
#   GET /api/lalastore-image/shop/<id>/<version>/hero.slides.0.image
from fastapi import APIRouter
from fastapi.responses import JSONResponse, Response

from utils.images import load_image
from utils.product_images import R2_FIELD_RE, product_key_at, load as load_r2

lalastore_image_router = APIRouter()

# <version> changes whenever the record is edited, so a URL always points to
# the same image and browsers / CDNs can keep it for a year.
_CACHE_HEADERS = {
    "Cache-Control": "public, max-age=31536000, immutable",
    "X-Content-Type-Options": "nosniff",
    # An image opened directly (e.g. an SVG) can't run scripts on our domain
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
}


@lalastore_image_router.get('/api/lalastore-image/{kind}/{object_id}/{version}/{field_path}')
def get_lalastore_image(kind: str, object_id: str, version: str, field_path: str):
    try:
        # Product images moved to Cloudflare R2: .../product/<id>/<keyhash>/r2.<n>
        r2_field = R2_FIELD_RE.match(field_path) if kind == "product" else None
        if r2_field:
            key = product_key_at(object_id, int(r2_field.group(1)), version)
            found = load_r2(key) if key else None
        else:
            found = load_image(kind, object_id, field_path)
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)
    if not found:
        return JSONResponse({'message': 'Image not found'}, status_code=404)
    data, media_type = found
    return Response(content=data, media_type=media_type, headers=_CACHE_HEADERS)
