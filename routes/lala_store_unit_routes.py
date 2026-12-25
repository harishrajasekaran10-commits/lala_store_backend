# routers/lalastore_unit_router.py
# Register it next to the product router:
#     app.include_router(lalastore_unit_router)
from typing import Optional

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from models.lala_store_unit import LalaStoreUnit
from utils.request import json_body


lalastore_unit_router = APIRouter()


@lalastore_unit_router.post('/api/lalastore-unit/save')
def create_lalastore_unit(data: dict = Depends(json_body)):
    try:
        seller_id = data.get("sellerId")
        name = " ".join(str(data.get("name") or "").split())  # trim + single spaces
        if not seller_id or not name:
            return JSONResponse({'message': 'sellerId and name are required'}, status_code=400)
        if len(name) > 20:
            return JSONResponse({'message': 'Unit name can be at most 20 characters'}, status_code=400)
        if LalaStoreUnit.exists(seller_id, name):
            return JSONResponse({'message': 'This unit already exists'}, status_code=409)

        result = LalaStoreUnit(seller_id=seller_id, name=name).save()
        return JSONResponse(
            {'message': 'Unit created', 'id': str(result.inserted_id), 'name': name},
            status_code=201,
        )
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# /api/lalastore-unit/list?sellerId=<id>  -> that shop's units
# Both URLs (with and without trailing slash) work, so no redirect happens.
@lalastore_unit_router.get('/api/lalastore-unit/list')
# @lalastore_unit_router.get('/api/lalastore-unit/list/')
def list_lalastore_units(sellerId: Optional[str] = None):
    try:
        return JSONResponse(LalaStoreUnit.find_all(sellerId))
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)