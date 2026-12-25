from typing import Optional

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from models.lala_store_category import (
    LalaStoreCategory,
    CategoryConflict,
    CategoryNotFound,
)
from models.lalastore_shopname import LalaStoreShopName
from utils.request import json_body


lalastore_category_router = APIRouter()


@lalastore_category_router.post('/api/lalastore-category/save')
def create_lalastore_category(data: dict = Depends(json_body)):
    try:
        seller_id = (data.get("sellerId") or "").strip()
        name = data.get("name") or ""
        parent_id = (data.get("parentId") or "").strip()

        if not seller_id or not name.strip():
            return JSONResponse({'message': 'sellerId and name are required'}, status_code=400)

        # The shop must really exist
        if not LalaStoreShopName.find_by_id(seller_id):
            return JSONResponse({'message': 'Shop not found'}, status_code=404)

        try:
            category = LalaStoreCategory.create(seller_id, name, parent_id)
        except CategoryConflict as ce:
            return JSONResponse({'message': str(ce)}, status_code=409)
        except ValueError as ve:
            return JSONResponse({'message': str(ve)}, status_code=400)

        return JSONResponse({
            'message': 'Category created',
            'id': category['id'],
            'name': category['name'],
            'parentId': category['parentId'],
            'level': category['level'],
        }, status_code=201)
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_category_router.get('/api/lalastore-category/list')
def list_lalastore_categories(sellerId: Optional[str] = None):
    try:
        return JSONResponse(LalaStoreCategory.find_all(sellerId))
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_category_router.put('/api/lalastore-category/update/{category_id}')
def update_lalastore_category(category_id: str, data: dict = Depends(json_body)):
    try:
        name = data.get("name") or ""
        if not name.strip():
            return JSONResponse({'message': 'name is required'}, status_code=400)
        try:
            category = LalaStoreCategory.rename(category_id, name)
        except CategoryNotFound as nf:
            return JSONResponse({'message': str(nf)}, status_code=404)
        except CategoryConflict as ce:
            return JSONResponse({'message': str(ce)}, status_code=409)
        except ValueError as ve:
            return JSONResponse({'message': str(ve)}, status_code=400)
        return JSONResponse({'message': 'Category updated', 'id': category['id'], 'name': category['name']})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_category_router.delete('/api/lalastore-category/delete/{category_id}')
def delete_lalastore_category(category_id: str):
    try:
        try:
            removed = LalaStoreCategory.delete(category_id)
        except CategoryNotFound as nf:
            return JSONResponse({'message': str(nf)}, status_code=404)
        return JSONResponse({'message': 'Category deleted', 'removed': removed})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)