import hmac
import os
from typing import Optional

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse
from models.lala_store_pricing import LalaStorePlan, LalaStorePlanRequest, PlanConflict
from models.lalastore_shopname import LalaStoreShopName
from utils.request import json_body


lalastore_pricing_router = APIRouter()


# Routes that change prices, or mark a plan as paid, need the header
#   X-Admin-Key: <your key>
# The key is read from the server setting LALA_ADMIN_KEY. If that setting is
# empty, those routes stay closed. The routes the shop owner's page uses
# (plans, upgrade, subscription) need no key.
def _admin_denied(key: Optional[str]):
    expected = os.environ.get("LALA_ADMIN_KEY", "")
    if not expected:
        return JSONResponse({'message': 'Admin key is not set on the server'}, status_code=403)
    if not key or not hmac.compare_digest(key, expected):
        return JSONResponse({'message': 'Not allowed'}, status_code=403)
    return None


# ---------------------------------------------------------------------- #
# For the Upgrade Plan page (no key needed)
# ---------------------------------------------------------------------- #

# All active plans, in the shape the page already uses:
#   { id, name, tagline, prices: { "yearly-1": [original, offer], ... }, features: [...] }
@lalastore_pricing_router.get('/api/lalastore-pricing/plans')
def list_lalastore_plans():
    try:
        plans = [LalaStorePlan.for_page(p) for p in LalaStorePlan.find_all()]
        return JSONResponse(plans)
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# The "Upgrade to ..." button.
# Body: { sellerId, planId, priceKey }   (priceKey: "monthly" | "yearly-1" | "yearly-2")
# "duration" is also accepted in place of "priceKey".
# This saves a Pending request. Mark it Active after the payment is received.
@lalastore_pricing_router.post('/api/lalastore-pricing/upgrade')
def request_lalastore_upgrade(data: dict = Depends(json_body)):
    try:
        seller_id = (data.get("sellerId") or "").strip()
        if not seller_id:
            return JSONResponse({'message': 'sellerId is required'}, status_code=400)

        plan_id = (data.get("planId") or "").strip()
        if not plan_id:
            return JSONResponse({'message': 'planId is required'}, status_code=400)

        price_key = (data.get("priceKey") or data.get("duration") or "").strip()

        # The shop must really exist
        if not LalaStoreShopName.find_by_id(seller_id):
            return JSONResponse({'message': 'Shop not found'}, status_code=404)

        try:
            request = LalaStorePlanRequest.create_for(seller_id, plan_id, price_key)
        except ValueError as ve:
            return JSONResponse({'message': str(ve)}, status_code=400)

        return JSONResponse(
            {'message': 'Upgrade request received', 'data': request},
            status_code=201,
        )
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# The plan a shop has now: the Active plan and the newest request.
# A shop that never asked gets { currentPlan: null, latestRequest: null }.
@lalastore_pricing_router.get('/api/lalastore-pricing/subscription/{seller_id}')
def get_lalastore_subscription(seller_id: str):
    try:
        return JSONResponse({
            'sellerId': seller_id,
            'currentPlan': LalaStorePlanRequest.find_current(seller_id),
            'latestRequest': LalaStorePlanRequest.find_latest(seller_id),
        })
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# One active plan.
@lalastore_pricing_router.get('/api/lalastore-pricing/get/{plan_id}')
def get_lalastore_plan(plan_id: str):
    try:
        plan = LalaStorePlan.find_by_plan_id(plan_id)
        if not plan:
            return JSONResponse({'message': 'Plan not found'}, status_code=404)
        return JSONResponse(LalaStorePlan.for_page(plan))
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# ---------------------------------------------------------------------- #
# Admin (needs the X-Admin-Key header)
# ---------------------------------------------------------------------- #

# Every plan, including the hidden ones.
@lalastore_pricing_router.get('/api/lalastore-pricing/list')
def list_all_lalastore_plans(x_admin_key: Optional[str] = Header(None)):
    try:
        denied = _admin_denied(x_admin_key)
        if denied:
            return denied
        return JSONResponse(LalaStorePlan.find_all(include_inactive=True))
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# Create a plan.
# Body: { planId, name, tagline, prices, features, order, active }
@lalastore_pricing_router.post('/api/lalastore-pricing/save')
def create_lalastore_plan(data: dict = Depends(json_body), x_admin_key: Optional[str] = Header(None)):
    try:
        denied = _admin_denied(x_admin_key)
        if denied:
            return denied

        try:
            plan = LalaStorePlan(
                plan_id=data.get("planId", ""),
                name=data.get("name", ""),
                tagline=data.get("tagline", ""),
                prices=data.get("prices", {}),
                features=data.get("features", []),
                order=data.get("order", 0),
                active=data.get("active", True),
            )
            plan.save()
        except PlanConflict as ce:
            return JSONResponse({'message': str(ce)}, status_code=409)
        except ValueError as ve:
            return JSONResponse({'message': str(ve)}, status_code=400)

        return JSONResponse({'message': 'Plan created successfully'}, status_code=201)
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# Change only the fields that are sent (name, tagline, prices, features, order, active).
@lalastore_pricing_router.put('/api/lalastore-pricing/update/{plan_id}')
def update_lalastore_plan(plan_id: str, payload: dict = Depends(json_body), x_admin_key: Optional[str] = Header(None)):
    try:
        denied = _admin_denied(x_admin_key)
        if denied:
            return denied

        try:
            updated = LalaStorePlan.update_plan(plan_id, payload)
        except ValueError as ve:
            return JSONResponse({'message': str(ve)}, status_code=400)
        if not updated:
            return JSONResponse({'message': 'Plan not found or not updated'}, status_code=404)
        return JSONResponse({'message': 'Plan updated successfully'})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_pricing_router.delete('/api/lalastore-pricing/delete/{plan_id}')
def delete_lalastore_plan(plan_id: str, x_admin_key: Optional[str] = Header(None)):
    try:
        denied = _admin_denied(x_admin_key)
        if denied:
            return denied

        deleted = LalaStorePlan.delete_plan(plan_id)
        if not deleted:
            return JSONResponse({'message': 'Plan not found'}, status_code=404)
        return JSONResponse({'message': 'Plan deleted successfully'})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# After the payment is received: mark an upgrade request Active (the plan then runs for its
# duration) or Cancelled.   Body: { "status": "Active" }
@lalastore_pricing_router.put('/api/lalastore-pricing/request-status/{request_id}')
def set_lalastore_request_status(request_id: str, payload: dict = Depends(json_body), x_admin_key: Optional[str] = Header(None)):
    try:
        denied = _admin_denied(x_admin_key)
        if denied:
            return denied

        try:
            saved = LalaStorePlanRequest.set_status(request_id, (payload.get("status") or "").strip())
        except ValueError as ve:
            return JSONResponse({'message': str(ve)}, status_code=400)
        if not saved:
            return JSONResponse({'message': 'Request not found'}, status_code=404)
        return JSONResponse({'message': 'Request updated successfully', 'data': saved})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# In your main file, register it with the other routers:
#
#   from routes.lala_store_pricing import lalastore_pricing_router
#   app.include_router(lalastore_pricing_router)


# ---------------------------------------------------------------------- #
# Startup: fill monthly / yearly-2 prices on any plan that only has
# yearly-1. Idempotent — safe on every process start.
# (The app.py lifespan also calls this; the try/except keeps it safe
#  in case this module is imported before mongo.init().)
# ---------------------------------------------------------------------- #
try:
    LalaStorePlan.backfill_prices()
except Exception:
    pass