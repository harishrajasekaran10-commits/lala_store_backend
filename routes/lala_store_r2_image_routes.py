# routes/lala_store_r2_image_routes.py
# Images stored in Cloudflare R2, served through the backend by their key:
#   GET /api/lalastore-image/r2/<sellerId>/<file>.webp
# (Product images use /api/lalastore-image/product/<id>/<version>/r2.<n>,
#  handled in routes/lala_store_image_routes.py.)
from fastapi import APIRouter
from fastapi.responses import JSONResponse, Response
from loguru import logger

from utils.product_images import R2_ROUTE, load

lalastore_r2_image_router = APIRouter()

# Keys never change content: a new image always gets a new name
_CACHE_HEADERS = {
    "Cache-Control": "public, max-age=31536000, immutable",
    "X-Content-Type-Options": "nosniff",
}


@lalastore_r2_image_router.get(R2_ROUTE + '/{seller_id}/{filename}')
def get_r2_image(seller_id: str, filename: str):
    try:
        found = load(f"{seller_id}/{filename}")
    except Exception as e:  # noqa: BLE001
        logger.error(f"R2 image read failed for {seller_id}/{filename}: {e}")
        return JSONResponse({'message': 'An error occurred'}, status_code=502)
    if not found:
        return JSONResponse({'message': 'Image not found'}, status_code=404)
    data, media_type = found
    return Response(content=data, media_type=media_type, headers=_CACHE_HEADERS)
