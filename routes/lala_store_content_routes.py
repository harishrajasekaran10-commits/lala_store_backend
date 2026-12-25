import re

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from models.lala_store_content import LalaStoreContent
from utils.request import json_body


lalastore_content_router = APIRouter()

EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


# Create or update (upsert) the store content of one seller
@lalastore_content_router.post('/api/lalastore-content/save')
def save_lalastore_content(data: dict = Depends(json_body)):
    try:
        seller_id = data.get("sellerId")
        if not seller_id:
            return JSONResponse({'message': 'sellerId is required'}, status_code=400)

        faqs = data.get("faqs") or []
        if any(bool(str(f.get("q") or "").strip()) != bool(str(f.get("a") or "").strip())
               for f in faqs if isinstance(f, dict)):
            return JSONResponse({'message': 'Each FAQ needs both a question and an answer.'}, status_code=400)

        email = str((data.get("contact") or {}).get("email") or "").strip()
        if email and not EMAIL_RE.match(email):
            return JSONResponse({'message': 'Enter a valid contact email.'}, status_code=400)

        saved = LalaStoreContent.save_content(seller_id, data)
        return JSONResponse({'message': 'Store content saved', 'content': saved})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# Returns the seller's content, or an empty content object if nothing is saved yet.
# Used by the dashboard and by the public shop pages.
@lalastore_content_router.get('/api/lalastore-content/get/{seller_id}')
def get_lalastore_content(seller_id: str):
    try:
        return JSONResponse(LalaStoreContent.find_by_seller(seller_id))
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_content_router.delete('/api/lalastore-content/delete/{seller_id}')
def delete_lalastore_content(seller_id: str):
    try:
        deleted = LalaStoreContent.delete_content(seller_id)
        if not deleted:
            return JSONResponse({'message': 'Store content not found'}, status_code=404)
        return JSONResponse({'message': 'Store content deleted successfully'})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)
    