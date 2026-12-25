# routes/lala_store_master_routes.py
# Read-only master (default) categories and units per storefront theme.
#   GET /api/lalastore-master/themes                    every theme + counts
#   GET /api/lalastore-master/categories?theme=bakery   flat list (all themes without ?theme)
#   GET /api/lalastore-master/units?theme=bakery        units (all themes without ?theme)
# The data is seeded from models/lala_store_master.py on startup.
from typing import Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from models.lala_store_master import (
    LalaStoreMasterCategory,
    LalaStoreMasterUnit,
    master_themes,
)

lalastore_master_router = APIRouter()


@lalastore_master_router.get('/api/lalastore-master/themes')
def list_master_themes():
    try:
        return JSONResponse(master_themes())
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_master_router.get('/api/lalastore-master/categories')
def list_master_categories(theme: Optional[str] = None):
    try:
        return JSONResponse(LalaStoreMasterCategory.find_all(theme))
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_master_router.get('/api/lalastore-master/units')
def list_master_units(theme: Optional[str] = None):
    try:
        return JSONResponse(LalaStoreMasterUnit.find_all(theme))
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)
