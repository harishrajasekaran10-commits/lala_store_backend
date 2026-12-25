from datetime import datetime, timezone
import logging

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from models.lala_store_coupon import LalaStoreCoupon
from utils.request import json_body


logger = logging.getLogger(__name__)
lalastore_coupon_router = APIRouter()


@lalastore_coupon_router.post('/api/lalastore-coupons/save')
def save_coupon(data: dict = Depends(json_body)):
    try:
        seller_id = data.get("sellerId")

        if not seller_id:
            return JSONResponse(
                {'success': False, 'message': 'sellerId is required'},
                status_code=400
            )

        coupon = LalaStoreCoupon.create_coupon(seller_id, data)

        if coupon.get("success") is False:
            return JSONResponse(coupon, status_code=200)

        return JSONResponse({
            'success': True,
            'message': 'Coupon created',
            'coupon': coupon
        }, status_code=200)

    except ValueError as e:
        return JSONResponse(
            {'success': False, 'message': str(e)},
            status_code=400
        )

    except Exception as e:
        return JSONResponse(
            {'success': False, 'message': 'An error occurred', 'error': str(e)},
            status_code=500
        )


@lalastore_coupon_router.get('/api/lalastore-coupons/list/{seller_id}')
def list_coupons(seller_id: str):
    try:
        return JSONResponse(LalaStoreCoupon.find_by_seller(seller_id))
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# ✅ VALIDATE — now accepts userId so per-user check runs
@lalastore_coupon_router.post('/api/lalastore-coupons/validate')
def validate_coupon(data: dict = Depends(json_body)):
    try:
        seller_id = data.get("sellerId")
        code = data.get("code")
        cart_total = float(data.get("cartTotal") or 0)
        user_id = data.get("userId")   # ← NEW

        if not seller_id or not code:
            return JSONResponse({'message': 'sellerId and code are required'}, status_code=400)

        result = LalaStoreCoupon.validate_coupon(
            seller_id, code, cart_total, user_id
        )

        return JSONResponse(
            {'success': result.pop("success", True), **result},
            status_code=200
        )
    except ValueError as e:
        return JSONResponse({'success': False, 'message': str(e)}, status_code=400)
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# ✅ REDEEM — call this AFTER order is created
@lalastore_coupon_router.post('/api/lalastore-coupons/redeem')
def redeem_coupon(data: dict = Depends(json_body)):
    try:
        coupon_id = data.get("couponId")
        user_id = data.get("userId")
        order_id = data.get("orderId")

        if not coupon_id or not user_id:
            return JSONResponse({'message': 'couponId and userId are required'}, status_code=400)

        LalaStoreCoupon.redeem_coupon(coupon_id, user_id, order_id)
        return JSONResponse({'success': True, 'message': 'Coupon redeemed'})
    except ValueError as e:
        return JSONResponse({'success': False, 'message': str(e)}, status_code=400)
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_coupon_router.delete('/api/lalastore-coupons/delete/{seller_id}/{code}')
def delete_coupon(seller_id: str, code: str):
    try:
        deleted = LalaStoreCoupon.delete_coupon(seller_id, code)
        if not deleted:
            return JSONResponse({'message': 'Coupon not found'}, status_code=404)
        return JSONResponse({'message': 'Coupon deleted successfully'})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)