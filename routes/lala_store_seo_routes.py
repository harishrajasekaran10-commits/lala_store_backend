# routers/lalastore_seo_router.py
# Register it next to the other routers:
#     app.include_router(lalastore_seo_router)
import re
from typing import Optional

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from models.lala_store_seo import LalaStoreSeo
from utils.request import json_body


lalastore_seo_router = APIRouter()

TEXT_LIMITS = {
    "metaTitle": 160,
    "metaDescription": 500,
    "keywords": 800,
    "author": 100,
    "canonicalUrl": 500,
    "ogTitle": 160,
    "ogDescription": 500,
    "ogImage": 3_000_000,   # an uploaded image (data: URL) can be long
    "locale": 12,
}
LABELS = {
    "metaTitle": "Meta title",
    "metaDescription": "Meta description",
    "keywords": "Keywords",
    "author": "Author",
    "canonicalUrl": "Canonical URL",
    "ogTitle": "Social title",
    "ogDescription": "Social description",
    "ogImage": "Social image",
    "locale": "Locale",
}
ROBOTS = ("index, follow", "noindex, nofollow")
TWITTER_CARDS = ("summary", "summary_large_image")
HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


@lalastore_seo_router.post('/api/lalastore-seo/save')
@lalastore_seo_router.post('/api/lalastore-seo/save/')
def save_lalastore_seo(data: dict = Depends(json_body)):
    try:
        seller_id = data.get("sellerId")
        if not seller_id:
            return JSONResponse({'message': 'sellerId is required'}, status_code=400)

        fields = {}
        for key, limit in TEXT_LIMITS.items():
            value = " ".join(str(data.get(key) or "").split())
            if len(value) > limit:
                return JSONResponse(
                    {'message': f'{LABELS[key]} is too long (max {limit} characters)'},
                    status_code=400,
                )
            if key == "canonicalUrl" and value and not re.match(r"^https?://", value, re.I):
                return JSONResponse(
                    {'message': 'Canonical URL must start with http:// or https://'},
                    status_code=400,
                )
            if key == "ogImage" and value and not re.match(r"^(https?://|data:image/|/)", value, re.I):
                return JSONResponse(
                    {'message': 'Social image must be a link (http/https) or an uploaded image'},
                    status_code=400,
                )
            fields[key] = value

        robots = data.get("robots") or "index, follow"
        if robots not in ROBOTS:
            return JSONResponse({'message': 'robots must be "index, follow" or "noindex, nofollow"'}, status_code=400)
        fields["robots"] = robots

        card = data.get("twitterCard") or "summary_large_image"
        if card not in TWITTER_CARDS:
            return JSONResponse({'message': 'twitterCard must be "summary" or "summary_large_image"'}, status_code=400)
        fields["twitterCard"] = card

        color = data.get("themeColor") or "#0b7a3b"
        if not HEX_COLOR.match(color):
            return JSONResponse({'message': 'Theme color must look like #0b7a3b'}, status_code=400)
        fields["themeColor"] = color

        LalaStoreSeo.upsert(seller_id, fields)
        return JSONResponse({'message': 'SEO settings saved'})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_seo_router.get('/api/lalastore-seo/get')
@lalastore_seo_router.get('/api/lalastore-seo/get/')
def get_lalastore_seo(sellerId: Optional[str] = None):
    try:
        if not sellerId:
            return JSONResponse({'message': 'sellerId is required'}, status_code=400)
        doc = LalaStoreSeo.find(sellerId)
        return JSONResponse(doc or {})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)