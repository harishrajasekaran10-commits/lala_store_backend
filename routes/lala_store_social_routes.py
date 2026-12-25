from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from models.lala_store_social import LalaStoreSocial, SOCIAL_FIELDS
from models.lalastore_shopname import LalaStoreShopName
from utils.request import json_body


lalastore_social_router = APIRouter()


def _links_of(doc):
    """Only the six links (empty strings when nothing is saved yet)."""
    doc = doc or {}
    return {f: doc.get(f, "") for f in SOCIAL_FIELDS}


# Create the social links of a shop, or replace them if they already exist.
@lalastore_social_router.post('/api/lalastore-social/save')
def save_lalastore_social(data: dict = Depends(json_body)):
    try:
        seller_id = (data.get("sellerId") or "").strip()
        if not seller_id:
            return JSONResponse({'message': 'sellerId is required'}, status_code=400)

        # The shop must really exist
        if not LalaStoreShopName.find_by_id(seller_id):
            return JSONResponse({'message': 'Shop not found'}, status_code=404)

        try:
            social = LalaStoreSocial(
                seller_id=seller_id,
                facebook=data.get("facebook", ""),
                twitter=data.get("twitter", ""),
                instagram=data.get("instagram", ""),
                linkedin=data.get("linkedin", ""),
                youtube=data.get("youtube", ""),
                pinterest=data.get("pinterest", ""),
            )
        except ValueError as ve:
            return JSONResponse({'message': str(ve)}, status_code=400)

        social.save()
        return JSONResponse({'message': 'Social links saved', 'data': social.links()}, status_code=201)
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# Social links of one shop. A shop with nothing saved gets six empty links.
@lalastore_social_router.get('/api/lalastore-social/get/{seller_id}')
def get_lalastore_social(seller_id: str):
    try:
        doc = LalaStoreSocial.find_by_seller(seller_id)
        return JSONResponse({'sellerId': seller_id, **_links_of(doc)})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# Change only the links that are sent.
@lalastore_social_router.put('/api/lalastore-social/update/{seller_id}')
def update_lalastore_social(seller_id: str, payload: dict = Depends(json_body)):
    try:
        try:
            updated = LalaStoreSocial.update_links(seller_id, payload)
        except ValueError as ve:
            return JSONResponse({'message': str(ve)}, status_code=400)
        if not updated:
            return JSONResponse({'message': 'Social links not found or not updated'}, status_code=404)
        return JSONResponse({'message': 'Social links updated successfully'})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_social_router.delete('/api/lalastore-social/delete/{seller_id}')
def delete_lalastore_social(seller_id: str):
    try:
        deleted = LalaStoreSocial.delete_links(seller_id)
        if not deleted:
            return JSONResponse({'message': 'Social links not found'}, status_code=404)
        return JSONResponse({'message': 'Social links deleted successfully'})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# In your main file, register it with the other routers:
#
#   from routes.lala_store_social_routes import lalastore_social_router
#   app.include_router(lalastore_social_router)