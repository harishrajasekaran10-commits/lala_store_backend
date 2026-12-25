import os

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from models.lala_store_otp import LalaStoreOtp
from models.lala_store_order import LalaStoreOrder
from models.lala_store_customer import LalaStoreCustomer
from models.lala_store_customer_auth import (
    LalaStoreCustomerSession, LalaStoreCustomerCart,
)
from utils.request import json_body
from utils.sms_service import send_otp_sms
from utils.customer_notification_service import (
    notify_customer_login_success,
)


lalastore_customer_auth_router = APIRouter()

# Special test mobile: always allowed, fixed OTP, no SMS sent
TEST_MOBILE = "9944850325"
TEST_OTP = "111111"


def _valid_mobile(m: str) -> bool:
    return m.isdigit() and len(m) == 10 and m[0] in "6789"


def _is_test_mobile(mobile: str) -> bool:
    return mobile == TEST_MOBILE


def _otp_key(mobile: str) -> str:
    # Separate from the business OTP, so the two logins never mix
    return "cust:" + mobile


def _token(request: Request) -> str:
    h = request.headers.get("Authorization", "")
    return h[7:].strip() if h.startswith("Bearer ") else ""


def _session(request: Request):
    s = LalaStoreCustomerSession.find(_token(request))
    if s:
        # Any logged-in request (cart, orders, ping...) counts as "seen / online"
        try:
            LalaStoreCustomer.touch_seen(s["mobile"])
        except Exception:
            pass
    return s


@lalastore_customer_auth_router.post('/api/lalastore-customer-auth/send')
def customer_send_otp(data: dict = Depends(json_body)):
    try:
        mobile = str(data.get("mobile") or "").strip()
        if not _valid_mobile(mobile):
            return JSONResponse({'message': 'Valid 10-digit mobile number is required'}, status_code=400)

        # Test mobile: skip SMS, always use the fixed OTP
        if _is_test_mobile(mobile):
            return JSONResponse({
                'message': 'OTP sent successfully',
                'demoOtp': TEST_OTP
            })

        otp = LalaStoreOtp.create(_otp_key(mobile))

        demo = os.environ.get("LALASTORE_DEMO_OTP") == "1"
        print(f"[LalaStore Customer OTP] {mobile}: {otp}")

        ok, info = send_otp_sms(mobile, otp)
        if not ok and not demo:
            return JSONResponse({'message': 'Could not send SMS. Please try again later.',
                                 'error': info}, status_code=502)

        resp = {'message': 'OTP sent successfully'}
        if demo:
            resp['demoOtp'] = otp
        return JSONResponse(resp)
    except ValueError as ve:
        return JSONResponse({'message': str(ve)}, status_code=400)
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_customer_auth_router.post('/api/lalastore-customer-auth/verify')
def customer_verify_otp(data: dict = Depends(json_body)):
    try:
        mobile = str(data.get("mobile") or "").strip()
        otp = str(data.get("otp") or "").strip()

        if not _valid_mobile(mobile) or not otp:
            return JSONResponse({'message': 'Mobile number and OTP are required'}, status_code=400)

        if _is_test_mobile(mobile):
            if otp != TEST_OTP:
                return JSONResponse({'message': 'Invalid or expired OTP', 'verified': False}, status_code=400)
        else:
            if not LalaStoreOtp.verify(_otp_key(mobile), otp):
                return JSONResponse({'message': 'Invalid or expired OTP', 'verified': False}, status_code=400)
            LalaStoreOtp.consume_verified(_otp_key(mobile))

        # create() also saves this login in the customer record
        session = LalaStoreCustomerSession.create(mobile)

        return JSONResponse({'message': 'Login successful', 'verified': True, **session})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_customer_auth_router.post('/api/lalastore-customer-auth/logout')
def customer_logout(request: Request):
    try:
        token = _token(request)

        # Keep the mobile on the saved cart, so the abandoned-cart WhatsApp
        # reminder still reaches the customer after logout
        s = None
        try:
            s = LalaStoreCustomerSession.find(token)
            if s:
                from utils.database import mongo
                mongo.db.lala_store_customer_cart.update_one(
                    {"_id": s["customerId"], "mobile": {"$exists": False}},
                    {"$set": {"mobile": s["mobile"]}},
                )
        except Exception:
            pass  # never block the logout

        # Remove ALL sessions of this customer (other browsers / devices too),
        # so the cart reminder sees them as logged out
        try:
            if s:
                LalaStoreCustomerSession.delete_all(s["customerId"])
        except Exception:
            pass  # never block the logout

        LalaStoreCustomerSession.delete(token)
        return JSONResponse({'message': 'Logged out'})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# Only THIS customer's orders (taken from the token, never from the URL)
@lalastore_customer_auth_router.get('/api/lalastore-customer-auth/orders')
def customer_orders(request: Request):
    try:
        s = _session(request)
        if not s:
            return JSONResponse({'message': 'Please log in again'}, status_code=401)
        return JSONResponse(LalaStoreOrder.find_all(customer_id=s["customerId"]))
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_customer_auth_router.get('/api/lalastore-customer-auth/cart')
def customer_get_cart(request: Request):
    try:
        s = _session(request)
        if not s:
            return JSONResponse({'message': 'Please log in again'}, status_code=401)
        return JSONResponse({'lines': LalaStoreCustomerCart.get(s["customerId"])})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_customer_auth_router.put('/api/lalastore-customer-auth/cart')
def customer_save_cart(request: Request, data: dict = Depends(json_body)):
    try:
        s = _session(request)
        if not s:
            return JSONResponse({'message': 'Please log in again'}, status_code=401)
        # The mobile is saved with the cart so the abandoned-cart WhatsApp
        # reminder still reaches the customer after they log out
        lines = LalaStoreCustomerCart.set(s["customerId"], data.get("lines"), s["mobile"])
        return JSONResponse({'lines': lines})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# Seller dashboard: customers who logged in on the online store (with mobile number)
@lalastore_customer_auth_router.get('/api/lalastore-customer-auth/online-customers')
def online_customers(request: Request):
    try:
        # TODO: add the same seller-token check you use on your other dashboard routes
        return JSONResponse(
            {'customers': LalaStoreCustomer.list_online()},
            headers={"Cache-Control": "no-store"},
        )
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# Heartbeat from the online store (every ~30s while the customer has the store open)
@lalastore_customer_auth_router.post('/api/lalastore-customer-auth/ping')
def customer_ping(request: Request):
    try:
        s = _session(request)  # _session already marks the customer as seen
        if not s:
            return JSONResponse({'message': 'Please log in again'}, status_code=401)
        return JSONResponse({'ok': True})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# Save the customer's name (asked on the login screen)
@lalastore_customer_auth_router.post('/api/lalastore-customer-auth/profile')
def customer_profile(request: Request, data: dict = Depends(json_body)):
    try:
        s = _session(request)
        if not s:
            return JSONResponse({'message': 'Please log in again'}, status_code=401)
        name = " ".join(str(data.get("name") or "").split())[:60]
        if len(name) < 2:
            return JSONResponse({'message': 'Please enter your name'}, status_code=400)
        LalaStoreCustomer.set_name(s["mobile"], name)
        return JSONResponse({'name': name})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)