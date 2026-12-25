# routes/customer_profile_route.py
"""
Customer profile API for the LALA Store user profile page.

Collection: lala_store_customer

Endpoints (match the frontend `customerProfile.ts` exactly)
-----------------------------------------------------------
GET  /api/lalastore-customer/profile/{customer_id}
     -> returns the saved profile (or an empty shape if none yet)

PUT  /api/lalastore-customer/profile/{customer_id}
     -> upsert the profile (this is what `saveCustomerProfile` sends)

POST /api/lalastore-customer/profile/{customer_id}
     -> alias of PUT, in case a client sends POST

Notes
-----
- customer_id must be a deterministic ObjectId derived from the mobile
  number (sha256(mobile)[:12]) — that is exactly what
  LalaStoreCustomer.oid_from_mobile() produces, and what the order flow
  stores as customerId.
- PUT upserts, so the first address save works even if the customer
  document does not exist yet.
- The legacy `address` field is kept in sync for the order flow
  (routes/lalastore_order_routes.py -> LalaStoreCustomer.find_or_create).
"""

from datetime import datetime, timezone
import hashlib
import logging
import re

from bson import ObjectId
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from utils.customer_notification_service import notify_customer_login_success
from utils.database import mongo
from utils.request import json_body

logger = logging.getLogger(__name__)
customer_profile_router = APIRouter()

COLLECTION = "lala_store_customer"

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

PROFILE_FIELDS = (
    "name",
    "street",
    "landmark",
    "city",
    "state",
    "pincode",
    "secondaryMobile",
    "currentAddress",
    "permanentAddress",
)


def _normalize_mobile(mobile: str) -> str:
    digits = re.sub(r"\D", "", mobile or "")
    return digits[-13:] if len(digits) > 13 else digits


def _oid_from_mobile(mobile: str):
    norm = _normalize_mobile(mobile)
    if not norm:
        return None
    return ObjectId(hashlib.sha256(norm.encode("utf-8")).digest()[:12])


def _serialize(doc: dict) -> dict:
    if not doc:
        return {}

    try:
        loyalty_points = int(doc.get("LoyaltyPoints") or 0)
    except (ValueError, TypeError):
        loyalty_points = 0

    return {
        "customerId": str(doc["_id"]),
        "mobile": doc.get("mobile", ""),
        "name": doc.get("name", ""),
        "street": doc.get("street", ""),
        "landmark": doc.get("landmark", ""),
        "city": doc.get("city", ""),
        "state": doc.get("state", ""),
        "pincode": doc.get("pincode", ""),
        "secondaryMobile": doc.get("secondaryMobile", ""),
        "currentAddress": doc.get("currentAddress", ""),
        "permanentAddress": doc.get("permanentAddress", ""),
        "LoyaltyPoints": loyalty_points,
        "CreateAt": doc["CreateAt"].isoformat() if doc.get("CreateAt") else None,
        "UpdateAt": doc["UpdateAt"].isoformat() if doc.get("UpdateAt") else None,
    }



def _validate_payload(data: dict):
    cleaned = {k: (data.get(k) or "").strip() for k in PROFILE_FIELDS}
    errors = []

    if len(cleaned["name"]) < 2:
        errors.append("name must be at least 2 characters")
    if len(cleaned["street"]) < 5:
        errors.append("street must be at least 5 characters")
    if not cleaned["city"]:
        errors.append("city is required")
    if not cleaned["state"]:
        errors.append("state is required")

    pin = cleaned["pincode"]
    if not pin or not pin.isdigit() or len(pin) != 6 or pin[0] == "0":
        errors.append("pincode must be a valid 6 digit Indian pincode")

    sec = cleaned["secondaryMobile"]
    if sec and not re.fullmatch(r"[6-9][0-9]{9}", sec):
        errors.append("secondaryMobile must be a valid 10 digit number")

    return cleaned, errors


def _build_legacy_address(cleaned: dict) -> str:
    parts = [
        cleaned.get("street", ""),
        cleaned.get("landmark", ""),
        cleaned.get("city", ""),
        cleaned.get("state", ""),
        cleaned.get("pincode", ""),
    ]
    return ", ".join(p for p in parts if p)


# fcm-token function

@customer_profile_router.post("/api/lalastore-customer/profile/fcm-token")
def save_fcm_token(data: dict = Depends(json_body)):
    """
    Called from the Flutter app right after OTP verify.
    Body: { "mobile": "9876543210", "fcmToken": "..." }
    Stores fcmToken on the lala_store_customer doc (upsert).
    Also sends the 'Login successful' push HERE — token is guaranteed to
    exist now, so the old race condition in /verify is gone.
    """
    try:
        mobile = _normalize_mobile(str(data.get("mobile") or ""))
        fcm_token = (data.get("fcmToken") or "").strip()

        if not mobile:
            return JSONResponse({"message": "mobile is required"}, status_code=400)
        if not fcm_token:
            return JSONResponse({"message": "fcmToken is required"}, status_code=400)

        oid = _oid_from_mobile(mobile)
        if oid is None:
            return JSONResponse({"message": "Invalid mobile"}, status_code=400)

        now = datetime.now(timezone.utc)

        existing = mongo.db[COLLECTION].find_one({"_id": oid}, {"fcmToken": 1})
        old_token = ((existing or {}).get("fcmToken") or "").strip()
        is_new_login = old_token != fcm_token

        mongo.db[COLLECTION].update_one(
            {"_id": oid},
            {
                "$set": {
                    "fcmToken": fcm_token,
                    "fcmTokenUpdatedAt": now,
                    "UpdateAt": now,
                },
                "$setOnInsert": {
                    "mobile": mobile,
                    "CreateAt": now,
                },
            },
            upsert=True,
        )

        if is_new_login:
            try:
                notify_customer_login_success(str(oid), mobile)
            except Exception:
                logger.exception("Login success push failed for %s", mobile)

        return JSONResponse({"ok": True})
    except Exception as e:
        logger.exception("Save FCM token failed")
        return JSONResponse(
            {"message": "An error occurred", "error": str(e)},
            status_code=500,
        )

# ---------------------------------------------------------------------------
# GET: read the profile
# ---------------------------------------------------------------------------

@customer_profile_router.get("/api/lalastore-customer/profile/{customer_id}")
def get_customer_profile(customer_id: str):
    try:
        try:
            oid = ObjectId(customer_id)
        except Exception:
            return JSONResponse(
                {"message": "Invalid customer id"}, status_code=400
            )

        doc = mongo.db[COLLECTION].find_one({"_id": oid})
        if not doc:
            return JSONResponse(
                {
                    "customerId": customer_id,
                    "mobile": "",
                    "name": "",
                    "street": "",
                    "landmark": "",
                    "city": "",
                    "state": "",
                    "pincode": "",
                    "secondaryMobile": "",
                    "currentAddress": "",
                    "permanentAddress": "",
                    "LoyaltyPoints": "",
                    "CreateAt": None,
                    "UpdateAt": None,
                }
            )

        return JSONResponse(_serialize(doc))
    except Exception as e:
        logger.exception("Get customer profile failed")
        return JSONResponse(
            {"message": "An error occurred", "error": str(e)}, status_code=500
        )


# ---------------------------------------------------------------------------
# PUT / POST: create or update the profile
# ---------------------------------------------------------------------------

def _save_profile(customer_id: str, data: dict):
    # 1) URL customer_id must be a valid ObjectId
    try:
        oid = ObjectId(customer_id)
    except Exception:
        return JSONResponse(
            {"message": "Invalid customer id"}, status_code=400
        )

    # 2) If mobile is provided, it must hash to the same customer id
    mobile = _normalize_mobile(str(data.get("mobile") or ""))
    if mobile:
        expected = _oid_from_mobile(mobile)
        if expected is None or str(expected) != customer_id:
            return JSONResponse(
                {"message": "Mobile does not match customer id"}, status_code=400
            )

    # 3) Validate required fields
    cleaned, errors = _validate_payload(data)
    if errors:
        return JSONResponse({"errors": errors}, status_code=400)

    # 4) Build the $set document (no mobile here!)
    now = datetime.now(timezone.utc)
    patch = dict(cleaned)
    patch["UpdateAt"] = now
    patch["address"] = _build_legacy_address(cleaned)

    # 5) Upsert — mobile + CreateAt only on insert
    set_on_insert = {"CreateAt": now}
    if mobile:
        set_on_insert["mobile"] = mobile

    mongo.db[COLLECTION].update_one(
        {"_id": oid},
        {"$set": patch, "$setOnInsert": set_on_insert},
        upsert=True,
    )

    # 6) Return the saved profile
    doc = mongo.db[COLLECTION].find_one({"_id": oid})
    return JSONResponse(_serialize(doc))

@customer_profile_router.put("/api/lalastore-customer/profile/{customer_id}")
def put_customer_profile(customer_id: str, data: dict = Depends(json_body)):
    try:
        data.pop("LoyaltyPoints", None)
        return _save_profile(customer_id, data)
    except Exception as e:
        logger.exception("Save customer profile failed")
        return JSONResponse(
            {"message": "An error occurred", "error": str(e)}, status_code=500
        )


@customer_profile_router.post("/api/lalastore-customer/profile/{customer_id}")
def post_customer_profile(customer_id: str, data: dict = Depends(json_body)):
    try:
        return _save_profile(customer_id, data)
    except Exception as e:
        logger.exception("Save customer profile failed (POST)")
        return JSONResponse(
            {"message": "An error occurred", "error": str(e)}, status_code=500
        )
        