from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from models.lala_store_coming_soon import LalaStoreComingSoon
from models.lalastore_shopname import LalaStoreShopName
from utils.request import json_body


lalastore_coming_soon_router = APIRouter()


def _settings_of(doc):
    """Only the fields the page needs."""
    return {
        "enabled": bool(doc.get("enabled", False)),
        "launchDate": doc.get("launchDate", ""),
        "message": doc.get("message", ""),
        "banners": doc.get("banners", []),
    }


# Create the Coming Soon settings of a shop, or replace them if they already exist.
@lalastore_coming_soon_router.post('/api/lalastore-comingsoon/save')
def save_lalastore_coming_soon(data: dict = Depends(json_body)):
    try:
        seller_id = (data.get("sellerId") or "").strip()
        if not seller_id:
            return JSONResponse({'message': 'sellerId is required'}, status_code=400)

        # The shop must really exist
        if not LalaStoreShopName.find_by_id(seller_id):
            return JSONResponse({'message': 'Shop not found'}, status_code=404)

        try:
            settings = LalaStoreComingSoon(
                seller_id=seller_id,
                enabled=data.get("enabled", False),
                launch_date=data.get("launchDate", ""),
                message=data.get("message", ""),
                banners=data.get("banners", []),
            )
        except ValueError as ve:
            return JSONResponse({'message': str(ve)}, status_code=400)

        settings.save()
        return JSONResponse(
            {'message': 'Coming soon settings saved', 'data': settings.settings()},
            status_code=201,
        )
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# Settings of one shop. A shop with nothing saved gets the defaults
# (switched off, no date, the default message, no banners).
@lalastore_coming_soon_router.get('/api/lalastore-comingsoon/get/{seller_id}')
def get_lalastore_coming_soon(seller_id: str):
    try:
        doc = LalaStoreComingSoon.find_by_seller(seller_id)
        if not doc:
            return JSONResponse(LalaStoreComingSoon.defaults(seller_id))
        return JSONResponse({'sellerId': seller_id, **_settings_of(doc)})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# Change only the fields that are sent.
@lalastore_coming_soon_router.put('/api/lalastore-comingsoon/update/{seller_id}')
def update_lalastore_coming_soon(seller_id: str, payload: dict = Depends(json_body)):
    try:
        try:
            updated = LalaStoreComingSoon.update_settings(seller_id, payload)
        except ValueError as ve:
            return JSONResponse({'message': str(ve)}, status_code=400)
        if not updated:
            return JSONResponse({'message': 'Coming soon settings not found or not updated'}, status_code=404)
        return JSONResponse({'message': 'Coming soon settings updated successfully'})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_coming_soon_router.delete('/api/lalastore-comingsoon/delete/{seller_id}')
def delete_lalastore_coming_soon(seller_id: str):
    try:
        deleted = LalaStoreComingSoon.delete_settings(seller_id)
        if not deleted:
            return JSONResponse({'message': 'Coming soon settings not found'}, status_code=404)
        return JSONResponse({'message': 'Coming soon settings deleted successfully'})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# In your main file, register it with the other routers:
#
#   from routes.lala_store_coming_soon_routes import lalastore_coming_soon_router
#   app.include_router(lalastore_coming_soon_router)