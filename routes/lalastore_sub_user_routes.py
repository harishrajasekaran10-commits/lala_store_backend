import logging

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from models.lala_store_sub_user import LalaStoreSubUser
from utils.request import json_body



logger = logging.getLogger(__name__)
lalastore_sub_user_router = APIRouter()


@lalastore_sub_user_router.get('/api/lalastore-sub-users/list/{seller_id}')
def list_sub_users(seller_id: str):
    try:
        return JSONResponse(LalaStoreSubUser.find_by_seller(seller_id))
    except Exception as e:
        return JSONResponse(
            {'success': False, 'message': 'An error occurred', 'error': str(e)},
            status_code=500
        )


@lalastore_sub_user_router.post('/api/lalastore-sub-users/save')
def save_sub_user(data: dict = Depends(json_body)):
    try:
        seller_id = data.get("sellerId")
        if not seller_id:
            return JSONResponse(
                {'success': False, 'message': 'sellerId is required'},
                status_code=400
            )

        result = LalaStoreSubUser.create_user(seller_id, data)

        if result.get("success") is False:
            return JSONResponse(result, status_code=200)

        return JSONResponse({
            'success': True,
            'message': 'Sub-user created',
            'user': result["user"],
        }, status_code=200)

    except ValueError as e:
        return JSONResponse({'success': False, 'message': str(e)}, status_code=400)
    except Exception as e:
        return JSONResponse(
            {'success': False, 'message': 'An error occurred', 'error': str(e)},
            status_code=500
        )


@lalastore_sub_user_router.post('/api/lalastore-sub-users/update')
def update_sub_user(data: dict = Depends(json_body)):
    try:
        seller_id = data.get("sellerId")
        user_id = data.get("userId")
        if not seller_id or not user_id:
            return JSONResponse(
                {'success': False, 'message': 'sellerId and userId are required'},
                status_code=400
            )

        result = LalaStoreSubUser.update_user(seller_id, user_id, data)

        if result.get("success") is False:
            status = 404 if "not found" in result.get("message", "").lower() else 200
            return JSONResponse(result, status_code=status)

        return JSONResponse({
            'success': True,
            'message': 'Sub-user updated',
            'user': result["user"],
        }, status_code=200)

    except ValueError as e:
        return JSONResponse({'success': False, 'message': str(e)}, status_code=400)
    except Exception as e:
        return JSONResponse(
            {'success': False, 'message': 'An error occurred', 'error': str(e)},
            status_code=500
        )


@lalastore_sub_user_router.post('/api/lalastore-sub-users/toggle')
def toggle_sub_user(data: dict = Depends(json_body)):
    try:
        seller_id = data.get("sellerId")
        user_id = data.get("userId")
        is_active = data.get("isActive")

        if not seller_id or not user_id or is_active is None:
            return JSONResponse(
                {'success': False, 'message': 'sellerId, userId and isActive are required'},
                status_code=400
            )

        result = LalaStoreSubUser.toggle_active(seller_id, user_id, bool(is_active))
        if result.get("success") is False:
            return JSONResponse(result, status_code=404)
        return JSONResponse({'success': True, 'message': 'Status updated'})
    except Exception as e:
        return JSONResponse(
            {'success': False, 'message': 'An error occurred', 'error': str(e)},
            status_code=500
        )


@lalastore_sub_user_router.delete('/api/lalastore-sub-users/delete/{seller_id}/{user_id}')
def delete_sub_user(seller_id: str, user_id: str):
    try:
        deleted = LalaStoreSubUser.delete_user(seller_id, user_id)
        if not deleted:
            return JSONResponse({'success': False, 'message': 'Sub-user not found'}, status_code=404)
        return JSONResponse({'success': True, 'message': 'Sub-user deleted successfully'})
    except Exception as e:
        return JSONResponse(
            {'success': False, 'message': 'An error occurred', 'error': str(e)},
            status_code=500
        )