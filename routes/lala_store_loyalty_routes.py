from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from models.lala_store_loyalty import LalaStoreLoyalty
from utils.request import json_body


lalastore_loyalty_router = APIRouter()


# ---------- SETTINGS ----------
@lalastore_loyalty_router.get('/api/lalastore-loyalty/{seller_id}')
def get_loyalty_settings(seller_id: str):
    try:
        return JSONResponse(LalaStoreLoyalty.get_settings(seller_id))
    except Exception as e:
        return JSONResponse({'success': False, 'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_loyalty_router.put('/api/lalastore-loyalty/{seller_id}')
def save_loyalty_settings(seller_id: str, data: dict = Depends(json_body)):
    try:
        saved = LalaStoreLoyalty.save_settings(seller_id, data)
        return JSONResponse({'success': True, 'settings': saved})
    except ValueError as e:
        return JSONResponse({'success': False, 'message': str(e)}, status_code=400)
    except Exception as e:
        return JSONResponse({'success': False, 'message': 'An error occurred', 'error': str(e)}, status_code=500)


# ---------- EARN ----------
@lalastore_loyalty_router.post('/api/lalastore-loyalty/earn')
def earn_points(data: dict = Depends(json_body)):
    try:
        seller_id = data.get("sellerId")
        user_id = data.get("userId")
        order_id = data.get("orderId")
        order_total = float(data.get("orderTotal") or 0)

        if not seller_id or not user_id:
            return JSONResponse({'success': False, 'message': 'sellerId and userId are required'}, status_code=400)

        result = LalaStoreLoyalty.earn_points(seller_id, user_id, order_id, order_total)
        return JSONResponse(result, status_code=200)
    except Exception as e:
        return JSONResponse({'success': False, 'message': 'An error occurred', 'error': str(e)}, status_code=500)


# ---------- BALANCE ----------
@lalastore_loyalty_router.get('/api/lalastore-loyalty/balance/{seller_id}/{user_id}')
def loyalty_balance(seller_id: str, user_id: str):
    try:
        return JSONResponse(LalaStoreLoyalty.get_balance(seller_id, user_id))
    except Exception as e:
        return JSONResponse({'success': False, 'message': 'An error occurred', 'error': str(e)}, status_code=500)


# ---------- REDEEM ----------
@lalastore_loyalty_router.post('/api/lalastore-loyalty/redeem')
def redeem_points(data: dict = Depends(json_body)):
    try:
        seller_id = data.get("sellerId")
        user_id = data.get("userId")
        order_id = data.get("orderId")
        points = int(data.get("points") or 0)

        if not seller_id or not user_id:
            return JSONResponse({'success': False, 'message': 'sellerId and userId are required'}, status_code=400)

        result = LalaStoreLoyalty.redeem_points(seller_id, user_id, order_id, points)
        return JSONResponse(result, status_code=200)
    except ValueError as e:
        return JSONResponse({'success': False, 'message': str(e)}, status_code=400)
    except Exception as e:
        return JSONResponse({'success': False, 'message': 'An error occurred', 'error': str(e)}, status_code=500)


# ---------- EXPIRY (call from cron) ----------
@lalastore_loyalty_router.post('/api/lalastore-loyalty/expire')
def expire_loyalty_points(data: dict = Depends(json_body)):
    try:
        seller_id = data.get("sellerId")  # optional → sweep all if omitted
        return JSONResponse(LalaStoreLoyalty.expire_points(seller_id))
    except Exception as e:
        return JSONResponse({'success': False, 'message': 'An error occurred', 'error': str(e)}, status_code=500)