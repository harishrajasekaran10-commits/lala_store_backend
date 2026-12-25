# loyalty_router.py (or inside customer_profile_router file)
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
loyalty_router = APIRouter()
COLLECTION = "lala_store_customer"


@loyalty_router.post("/api/lalastore-customer/loyalty/update")
def update_loyalty(data: dict = Depends(json_body)):
    """
    Body: { customerId: str, LoyaltyPoints: int }
    FE computed the final value. BE just saves it.
    """
    try:
        customer_id = data.get("customerId")
        points = int(data.get("LoyaltyPoints", 0))

        if not customer_id:
            return JSONResponse({"message": "customerId required"}, status_code=400)
        if points < 0:
            return JSONResponse({"message": "LoyaltyPoints cannot be negative"}, status_code=400)

        try:
            oid = ObjectId(customer_id)
        except Exception:
            return JSONResponse({"message": "Invalid customer id"}, status_code=400)

        col = mongo.db[COLLECTION]

        result = col.update_one(
            {"_id": oid},
            {
                "$set": {
                    "LoyaltyPoints": points,
                    "UpdateAt": datetime.utcnow(),
                }
            },
        )

        if result.matched_count == 0:
            return JSONResponse({"message": "Customer not found"}, status_code=404)

        return JSONResponse({
            "customerId": customer_id,
            "LoyaltyPoints": points,
        })
    except Exception as e:
        logger.exception("Update loyalty failed")
        return JSONResponse(
            {"message": "An error occurred", "error": str(e)}, status_code=500
        )