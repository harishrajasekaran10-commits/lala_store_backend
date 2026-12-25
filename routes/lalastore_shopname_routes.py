from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from models.lalastore_shopname import LalaStoreShopName, ShopConflict
from models.lala_store_otp import LalaStoreOtp
from utils.request import json_body
from bson import ObjectId
from utils.database import mongo


lalastore_shopname_router = APIRouter()

BLOCKED_MESSAGE = "Your account has been blocked. Please contact your service provider."

# A shop can be deleted only when it has none of these.
# (collection name, singular label, plural label)   <-- change the names to match your database
SHOP_DATA = [
    ("lala_store_product", "product", "products"),
    ("lala_store_order", "order", "orders"),
    ("lala_store_category", "category", "categories"),
    ("lala_store_unit", "unit", "units"),
]

# Fields that may hold the shop id inside those collections
OWNER_FIELDS = ["sellerId", "seller_id", "shopId", "shop_id"]


def _blocked_response():
    return JSONResponse({'message': BLOCKED_MESSAGE, 'blocked': True}, status_code=403)


def _delete_blocker(shop_id: str, shop_name: str = "this shop") -> str:
    """Returns a message when the shop still has data, otherwise ''."""
    values = [shop_id]
    if ObjectId.is_valid(shop_id):
        values.append(ObjectId(shop_id))  # ids may be saved as string or as ObjectId
    flt = {"$or": [{f: {"$in": values}} for f in OWNER_FIELDS]}

    found = []
    for coll, one, many in SHOP_DATA:
        try:
            n = mongo.db[coll].count_documents(flt)
        except Exception:
            continue
        if n > 0:
            found.append(f"{n} {one if n == 1 else many}")

    if not found:
        return ""
    listed = found[0] if len(found) == 1 else ", ".join(found[:-1]) + " and " + found[-1]
    return f'Cannot delete "{shop_name}". It still has {listed}. Remove them first.'


def _iso(v):
    """Datetime -> ISO string (JSONResponse cannot send datetime objects)."""
    if isinstance(v, datetime):
        if v.tzinfo is None:
            v = v.replace(tzinfo=timezone.utc)
        return v.isoformat()
    return v or ""


def _attach_plans(shops):
    """Adds paymentPlan / subscriptionStartDate / subscriptionEndDate to each shop (one query for all)."""
    ids = []
    for s in shops:
        sid = str(s.get("_id") or s.get("id") or "")
        if ObjectId.is_valid(sid):
            ids.append(ObjectId(sid))
    if not ids:
        return
    rows = mongo.db.lala_store_shop.find(
        {"_id": {"$in": ids}},
        {"paymentPlan": 1, "subscriptionStartDate": 1, "subscriptionEndDate": 1},
    )
    by_id = {str(r["_id"]): r for r in rows}
    for s in shops:
        r = by_id.get(str(s.get("_id") or s.get("id") or ""))
        if r:
            s["paymentPlan"] = r.get("paymentPlan") or ""
            s["subscriptionStartDate"] = _iso(r.get("subscriptionStartDate"))
            s["subscriptionEndDate"] = _iso(r.get("subscriptionEndDate"))


@lalastore_shopname_router.post('/api/lalastore-shop/save-token')
def save_fcm_token(data: dict = Depends(json_body)):
    try:
        seller_id = data.get("sellerId")
        token = data.get("fcmToken")

        if not seller_id or not token:
            return JSONResponse(
                {'message': 'sellerId and fcmToken are required'},
                status_code=400
            )

        if not ObjectId.is_valid(seller_id):
            return JSONResponse(
                {'message': 'Invalid sellerId'},
                status_code=400
            )

        result = mongo.db.lala_store_shop.update_one(
            {"_id": ObjectId(seller_id)},
            {"$set": {"fcmToken": token}}
        )

        if result.matched_count == 0:
            return JSONResponse(
                {'message': 'Seller not found'},
                status_code=404
            )

        return JSONResponse(
            {'message': 'FCM token saved successfully'},
            status_code=200
        )
    except Exception as e:
        return JSONResponse(
            {'message': 'An error occurred', 'error': str(e)},
            status_code=500
        )


@lalastore_shopname_router.post('/api/lalastore-shopname/save')
def create_lalastore_shopname(data: dict = Depends(json_body)):
    try:
        mobile = (data.get("mobile") or "").strip()

        # A blocked shop's number can never be used to register again
        if LalaStoreShopName.is_blocked_mobile(mobile):
            return _blocked_response()

        # Special test mobile is always allowed
        is_test_mobile = mobile == "9944850325"

        # For normal users, the mobile must have passed OTP verification
        if not is_test_mobile and not LalaStoreOtp.is_verified(mobile):
            return JSONResponse({
                'message': 'Mobile number is not verified. Please verify the OTP again.'
            }, status_code=403)

        try:
            # register() also starts the 7 day free trial
            # (trial_start_date / is_trial_active=True / subscription_status="trial")
            shop = LalaStoreShopName.register(
                mobile=mobile,
                email=data.get("email", ""),
                shop=data.get("shop", ""),
                owner=data.get("owner", ""),
                city=data.get("city", ""),
                pincode=data.get("pincode", ""),
                category=data.get("category", ""),
                product_type=data.get("productType", "Physical"),
                slug=data.get("slug", ""),
                cover_photo=data.get("coverPhoto", ""),
                shop_logo=data.get("shopLogo", ""),
                about=data.get("about", ""),
                template=data.get("template", ""),
            )
        except ShopConflict as ce:
            return JSONResponse({'message': str(ce)}, status_code=409)

        except ValueError as ve:
            return JSONResponse({'message': str(ve)}, status_code=400)

        # Consume verification only for normal OTP users
        if not is_test_mobile:
            LalaStoreOtp.consume_verified(mobile)

        return JSONResponse({
            'message': 'Shop created successfully',
            'data': shop
        }, status_code=201)

    except Exception as e:
        return JSONResponse({
            'message': 'An error occurred',
            'error': str(e)
        }, status_code=500)


# Is this mobile number blocked by the admin?
#   GET /api/lalastore-shopname/block-status?mobile=9876543210  ->  {"blocked": true|false}
@lalastore_shopname_router.get('/api/lalastore-shopname/block-status')
def lalastore_block_status(mobile: Optional[str] = None):
    try:
        blocked = LalaStoreShopName.is_blocked_mobile(mobile or "")
        return JSONResponse({
            'blocked': blocked,
            'message': BLOCKED_MESSAGE if blocked else '',
        })
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# Is this store link free?  GET /api/lalastore-shopname/check-slug?slug=navven-textile
@lalastore_shopname_router.get('/api/lalastore-shopname/check-slug')
def check_lalastore_slug(slug: str = ''):
    try:
        available, message = LalaStoreShopName.check_slug(slug)
        return JSONResponse({'available': available, 'message': message})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# All shops. Blocked shops are hidden, except when the admin panel asks for them:
#   GET /api/lalastore-shopname/list                     -> without blocked shops
#   GET /api/lalastore-shopname/list?include_blocked=1   -> with blocked shops + plan details (admin)
@lalastore_shopname_router.get('/api/lalastore-shopname/list')
def list_lalastore_shopnames(include_blocked: str = ''):
    try:
        listA = list(LalaStoreShopName.find_all(include_blocked == '1'))
        if include_blocked == '1':  # admin panel only
            _attach_plans(listA)
        return JSONResponse(listA)
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# One shop by its store link (subdomain).  GET /api/lalastore-shopname/by-slug/harithsree
#   found            -> 200 shop
#   shop is Blocked  -> 403 {"blocked": true}   (frontend shows "THIS SHOP HAS BEEN BLOCKED")
#   not found        -> 404
@lalastore_shopname_router.get('/api/lalastore-shopname/by-slug/{slug}')
def get_lalastore_shopname_by_slug(slug: str):
    try:
        shop = LalaStoreShopName.find_by_slug(slug)

        if shop:
            # In case find_by_slug already returns blocked shops
            if shop.get('status') == 'Blocked':
                return _blocked_response()
            return JSONResponse(shop)

        # Not found by the normal lookup: it may be a blocked shop (they are
        # hidden from normal lookups). Check the database directly.
        clean = (slug or "").strip().lower()
        blocked_doc = mongo.db.lala_store_shop.find_one(
            {"slug": clean, "status": "Blocked"},
            {"_id": 1},
        )
        if blocked_doc:
            return _blocked_response()

        return JSONResponse({'message': 'Shop not found'}, status_code=404)
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# 7 day free trial status for the seller dashboard.
#   GET /api/lalastore-shopname/trial-status/{ShopNameId}
# Once the 7 days are over this saves is_trial_active=False and
# subscription_status="expired" in the database.
@lalastore_shopname_router.get('/api/lalastore-shopname/trial-status/{ShopNameId}')
def lalastore_trial_status(ShopNameId: str):
    try:
        if not ObjectId.is_valid(ShopNameId):
            return JSONResponse({'message': 'Invalid shop id'}, status_code=400)
        doc = mongo.db.lala_store_shop.find_one(
            {"_id": ObjectId(ShopNameId)},
            {"trial_start_date": 1, "is_trial_active": 1, "subscription_status": 1},
        )
        if not doc:
            return JSONResponse({'message': 'Shop not found'}, status_code=404)
        LalaStoreShopName.refresh_trial(doc)
        return JSONResponse(LalaStoreShopName.trial_payload(doc))
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_shopname_router.get('/api/lalastore-shopname/get/{objectId}')
def get_lalastore_shopname_by_id(objectId: str):
    try:
        # include_blocked=True so a blocked shop gives a clear 403, not a confusing 404
        shop = LalaStoreShopName.find_by_id(objectId, include_blocked=True)
        if not shop:
            return JSONResponse({'message': 'Shop not found'}, status_code=404)
        if shop.get('status') == 'Blocked':
            return _blocked_response()
        return JSONResponse(shop)
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_shopname_router.get('/api/lalastore-shopname/get')
def get_lalastore_shopname_by_query(mobile: Optional[str] = None):
    try:
        mobile = (mobile or "").strip()
        if not mobile:
            return JSONResponse({'message': 'mobile is required'}, status_code=400)
        shop = LalaStoreShopName.find_by_mobile(mobile, include_blocked=True)
        if not shop:
            return JSONResponse({'message': 'Shop not found'}, status_code=404)
        if shop.get('status') == 'Blocked':
            return _blocked_response()
        return JSONResponse(shop)
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_shopname_router.put('/api/lalastore-shopname/update/{ShopNameId}')
def update_lalastore_shopname(ShopNameId: str, payload: dict = Depends(json_body)):
    try:
        updated = LalaStoreShopName.update_shopname(ShopNameId, payload)
        if not updated:
            return JSONResponse({'message': 'Shop not found or not updated'}, status_code=404)
        return JSONResponse({'message': 'Shop updated successfully'})
    except ValueError as ve:
        return JSONResponse({'message': str(ve)}, status_code=400)
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# System Preference page: stores ALL its values in the shop record
# PUT /api/lalastore-shopname/system-preference/{ShopNameId}
@lalastore_shopname_router.put('/api/lalastore-shopname/system-preference/{ShopNameId}')
def save_lalastore_system_preference(ShopNameId: str, payload: dict = Depends(json_body)):
    try:
        shop = LalaStoreShopName.save_system_preference(ShopNameId, payload)
        if not shop:
            return JSONResponse({'message': 'Shop not found'}, status_code=404)
        return JSONResponse({'message': 'System preference saved successfully', 'data': shop})
    except ShopConflict as ce:
        return JSONResponse({'message': str(ce)}, status_code=409)
    except ValueError as ve:
        return JSONResponse({'message': str(ve)}, status_code=400)
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# Delete a shop (used by the admin panel).
#   DELETE /api/lalastore-shopname/admin/{ShopNameId}
# The shop is deleted ONLY when it has no products, orders, categories or units.
#   shop still has data -> 409 {"message": "Cannot delete ... Remove them first."}
@lalastore_shopname_router.delete('/api/lalastore-shopname/admin/{ShopNameId}')
def admin_delete_lalastore_shopname(ShopNameId: str):
    try:
        if not ObjectId.is_valid(ShopNameId):
            return JSONResponse({'message': 'Invalid shop id'}, status_code=400)

        shop = mongo.db.lala_store_shop.find_one({"_id": ObjectId(ShopNameId)}, {"shop": 1})
        if not shop:
            return JSONResponse({'message': 'Shop not found'}, status_code=404)

        blocker = _delete_blocker(ShopNameId, shop.get("shop") or "this shop")
        if blocker:
            return JSONResponse({'message': blocker}, status_code=409)

        deleted = LalaStoreShopName.delete_shopname(ShopNameId)
        if not deleted:
            return JSONResponse({'message': 'Shop not found'}, status_code=404)
        return JSONResponse({'message': 'Shop deleted successfully'})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_shopname_router.delete('/api/lalastore-shopname/delete/{ShopNameId}')
def delete_lalastore_shopname(ShopNameId: str):
    try:
        # Same rule here: a shop that still has data cannot be deleted
        if ObjectId.is_valid(ShopNameId):
            shop = mongo.db.lala_store_shop.find_one({"_id": ObjectId(ShopNameId)}, {"shop": 1})
            if shop:
                blocker = _delete_blocker(ShopNameId, shop.get("shop") or "this shop")
                if blocker:
                    return JSONResponse({'message': blocker}, status_code=409)

        deleted = LalaStoreShopName.delete_shopname(ShopNameId)
        if not deleted:
            return JSONResponse({'message': 'Shop not found'}, status_code=404)
        return JSONResponse({'message': 'Shop deleted successfully'})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)