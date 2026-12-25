import os
import traceback
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from models.lala_store_otp import LalaStoreOtp
from models.lala_store_sub_user import LalaStoreSubUser
from models.lalastore_shopname import LalaStoreShopName
from utils.request import json_body
from utils.sms_service import send_otp_sms
from models.lala_store_seller_auth import LalaStoreSellerSession

lalastore_otp_router = APIRouter()


def _valid_mobile(m: str) -> bool:
    return m.isdigit() and len(m) == 10 and m[0] in "6789"

@lalastore_otp_router.post('/api/lalastore-otp/send')
def send_otp(data: dict = Depends(json_body)):
    try:
        mobile = str(data.get("mobile") or "").strip()

        if not _valid_mobile(mobile):
            return JSONResponse(
                {'message': 'Valid 10-digit mobile number is required'},
                status_code=400
            )

        # Special static OTP for test login
        if mobile == "9944850325":
            return JSONResponse({
                'message': 'OTP sent successfully',
                'demoOtp': '111111'
            })

        # Normal OTP flow
        otp = LalaStoreOtp.create(mobile)

        demo = os.environ.get("LALASTORE_DEMO_OTP") == "1"
        print(f"[LalaStore OTP] {mobile}: {otp}")

        ok, info = send_otp_sms(mobile, otp)

        if not ok and not demo:
            return JSONResponse({
                'message': 'Could not send SMS. Please try again later.',
                'error': info
            }, status_code=502)

        resp = {'message': 'OTP sent successfully'}

        # Only for development: set LALASTORE_DEMO_OTP=1 in your env.
        # Never set this in production.
        if demo:
            resp['demoOtp'] = otp
            resp['smsStatus'] = info

        return JSONResponse(resp)

    except ValueError as ve:
        return JSONResponse({'message': str(ve)}, status_code=400)

    except Exception as e:
        print(f"Error sending OTP SMS: {e}")
        print(traceback.format_exc())
        return JSONResponse({
            'message': 'An error occurred',
            'error': str(e)
        }, status_code=500)

@lalastore_otp_router.post('/api/lalastore-otp/verify')
def verify_otp(data: dict = Depends(json_body)):
    try:
        mobile = str(data.get("mobile") or "").strip()
        otp = str(data.get("otp") or "").strip()

        if not mobile or not otp:
            return JSONResponse({
                'message': 'Mobile number and OTP are required',
                'verified': False
            }, status_code=400)
        if not _valid_mobile(mobile):
            return JSONResponse({
                'message': 'Valid 10-digit mobile number is required',
                'verified': False
            }, status_code=400)
        
        # Special static login
        if mobile == "9944850325" and otp == "111111":
            shop = LalaStoreShopName.find_by_mobile(mobile)

            if shop:
                seller_id = str(shop["_id"])
                token = LalaStoreSellerSession.create(seller_id)

                return JSONResponse({
                    'message': 'Login successful',
                    'verified': True,
                    'shop': shop,
                    'token': token,
                    'sellerId': seller_id
                })

            return JSONResponse({
                'message': 'OTP verified successfully',
                'verified': True,
                'shop': None
            })

        # Normal OTP verification
        if not LalaStoreOtp.verify(mobile, otp):
            return JSONResponse({
                'message': 'Invalid or expired OTP',
                'verified': False
            }, status_code=400)

        # Find existing seller
        shop = LalaStoreShopName.find_by_mobile(mobile)

        if shop:
            LalaStoreOtp.consume_verified(mobile)

            seller_id = str(shop["_id"])
            token = LalaStoreSellerSession.create(seller_id)

            return JSONResponse({
                "message": "Login successful",
                "verified": True,
                "shop": shop,
                "token": token,
                "sellerId": seller_id,
                "userType": "seller"
            })

        # Check sub-user if seller not found
        sub_user_data = LalaStoreSubUser.find_by_mobile(mobile)

        if sub_user_data:
            LalaStoreOtp.consume_verified(mobile)

            sub_user = sub_user_data["subUser"]
            shop = sub_user_data["shop"]

            seller_id = sub_user["parentSellerId"]

            # Generate authentication token
            token = LalaStoreSellerSession.create(seller_id)

            return JSONResponse({
                "message": "Login successful",
                "verified": True,
                "userType": "sub_user",
                "subUser": sub_user,
                "shop": shop,
                "sellerId": seller_id,
                "token": token,
                "permissions": sub_user.get("permissions", {})
            })

        return JSONResponse({
            'message': 'OTP verified successfully',
            'verified': True,
            'shop': None
        })

    except Exception as e:
        print(traceback.format_exc())
        return JSONResponse({
            'message': 'An error occurred',
            'error': str(e)
        }, status_code=500)