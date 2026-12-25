# routes/lalastore_deal_routes.py
import logging
from functools import wraps
from typing import Optional

from bson import ObjectId
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from models.lala_store_deal import (
    LalaStoreDeal, build_fields, iso, parse_dt, utcnow,
)
from utils.database import mongo
from utils.request import json_body

logger = logging.getLogger(__name__)
lalastore_deal_router = APIRouter()

_DATE_FIELDS = ("startsAt", "endsAt", "createdAt", "updatedAt")


def _err(message, status=400, **extra):
    return JSONResponse({"message": message, **extra}, status_code=status)


def _handle_errors(label):
    """ValueError -> 400 with its message; anything else -> logged 500."""
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except ValueError as e:
                return _err(str(e))
            except Exception as e:
                logger.exception(label)
                return _err("An error occurred", 500, error=str(e))
        return wrapper
    return decorator


def _find_deal(deal_id: str):
    """Find a deal by Mongo _id or public dealId."""
    key = {"_id": ObjectId(deal_id)} if ObjectId.is_valid(deal_id) else {"dealId": deal_id}
    return mongo.db.lala_store_deal.find_one(key)


def _serialize_deal(doc: dict) -> dict:
    """JSON-safe deal with a live computed status."""
    out = {**doc, "_id": str(doc["_id"])}
    out["id"] = out["dealId"] = doc.get("dealId") or out["_id"]
    out.setdefault("variants", [])
    for k in _DATE_FIELDS:
        if out.get(k):
            out[k] = iso(out[k])

    now = utcnow()
    starts, ends = parse_dt(doc.get("startsAt")), parse_dt(doc.get("endsAt"))
    if not doc.get("enabled", True):
        out["status"] = "Disabled"
    elif starts and now < starts:
        out["status"] = "Scheduled"
    elif ends and now > ends:
        out["status"] = "Expired"
    else:
        out["status"] = "Active"
    return out


def _validated_variants(product: dict, client_variants) -> list:
    """Check client variant prices against the product's variants."""
    if not isinstance(client_variants, list) or not client_variants:
        raise ValueError("variants array is required for variant products")

    by_id = {str(v.get("id") or ""): v for v in product.get("variants") or []}
    validated = []
    for cv in client_variants:
        vid = str((cv.get("variantId") if isinstance(cv, dict) else "") or "").strip()
        if vid not in by_id:
            raise ValueError(f"Invalid variantId: {vid}")

        original = float(by_id[vid].get("price") or 0)
        deal = float(cv.get("dealPrice") or 0)
        if original <= 0 or deal <= 0:
            raise ValueError(f"Deal price must be greater than 0 for variant {vid}")
        validated.append({
            "variantId": vid,
            "size": str(by_id[vid].get("size") or ""),
            "originalPrice": original,
            "dealPrice": deal,
            "discountPercent": max(round((original - deal) / original * 100), 0),
        })
    return validated


def _check_fields(fields: dict):
    if fields["appliesTo"] == "product" and fields["dealPrice"] <= 0:
        raise ValueError("Deal price must be greater than zero")
    if fields["endsAt"] <= fields["startsAt"]:
        raise ValueError("End time must be after start time")
    


# ---------------------------------------------------------------------------
# CREATE
# ---------------------------------------------------------------------------
@lalastore_deal_router.post("/api/lalastore-deal/save")
@_handle_errors("Deal creation failed")
def create_deal(data: dict = Depends(json_body)):
    seller_id = str(data.get("sellerId") or "").strip()
    product_id = str(data.get("productId") or "").strip()

    if not seller_id:
        return _err("sellerId is required")
    if not ObjectId.is_valid(product_id):
        return _err("Valid productId is required")

    product = mongo.db.lala_store_product.find_one(
        {"_id": ObjectId(product_id), "sellerId": seller_id}
    )
    if not product:
        return _err("Product not found", 404)

    now = utcnow()
    if mongo.db.lala_store_deal.find_one({
        "productId": product_id,
        "sellerId": seller_id,
        "enabled": {"$ne": False},
        "endsAt": {"$gt": now},
    }):
        return _err("This product already has an active or scheduled deal", 409)

    patch = {**data, "productId": product_id}
    if product.get("variants"):
        patch["variants"] = _validated_variants(product, data.get("variants"))
    else:
        patch["variants"] = []
        patch["originalPrice"] = product.get("price", 0)

    fields = build_fields(patch)
    _check_fields(fields)
    if fields["endsAt"] <= now:
        raise ValueError("Deal end time must be in the future")

    deal = LalaStoreDeal(seller_id=seller_id, fields=fields)
    deal.save()

    return JSONResponse({
        "message": "Deal created successfully",
        "id": deal.deal_id,
        "dealId": deal.deal_id,
        "_id": deal.mongo_id,
        **fields,
        "startsAt": iso(fields["startsAt"]),
        "endsAt": iso(fields["endsAt"]),
    }, status_code=201)


@lalastore_deal_router.get("/api/lalastore-deal/today")
@_handle_errors("Today deals failed")
def today_deals(sellerId: Optional[str] = None, page: int = 1, limit: int = 20):
    page = min(max(page, 1), 500)
    limit = min(max(limit, 1), 100)

    now = utcnow()
    q = {"enabled": {"$ne": False}, "startsAt": {"$lte": now}, "endsAt": {"$gte": now}}
    if sellerId:
        q["sellerId"] = sellerId

    col = mongo.db.lala_store_deal
    cursor = col.find(q).sort("endsAt", 1).skip((page - 1) * limit).limit(limit)
    return JSONResponse({
        "data": [_serialize_deal(d) for d in cursor],
        "total": col.count_documents(q),
        "page": page,
        "limit": limit,
    })


@lalastore_deal_router.get("/api/lalastore-deal/list")
@_handle_errors("Deal list failed")
def list_deals(sellerId: Optional[str] = None):
    q = {"sellerId": sellerId} if sellerId else {}
    cursor = mongo.db.lala_store_deal.find(q).sort("createdAt", -1)
    return JSONResponse([_serialize_deal(d) for d in cursor])


@lalastore_deal_router.get("/api/lalastore-deal/get/{deal_id}")
@_handle_errors("Deal fetch failed")
def get_deal(deal_id: str):
    doc = _find_deal(deal_id)
    if not doc:
        return _err("Deal not found", 404)
    return JSONResponse(_serialize_deal(doc))


@lalastore_deal_router.put("/api/lalastore-deal/update/{deal_id}")
@_handle_errors("Deal update failed")
def update_deal(deal_id: str, data: dict = Depends(json_body)):
    doc = _find_deal(deal_id)
    if not doc:
        return _err("Deal not found", 404)
    if str(data.get("sellerId") or "") != str(doc.get("sellerId")):
        return _err("Not allowed to edit this deal", 403)

    patch = {k: data[k] for k in ("variants", "dealPrice", "durationHours","discountType",) if k in data}
    if not patch:
        return _err("No editable fields provided")

    if "variants" in patch:
        product_id = str(doc.get("productId") or "")
        product = ObjectId.is_valid(product_id) and mongo.db.lala_store_product.find_one(
            {"_id": ObjectId(product_id)}
        )
        if not product:
            return _err("Product not found", 404)
        patch["variants"] = _validated_variants(product, patch["variants"])

    fields = build_fields(patch, doc)
    _check_fields(fields)
    safe = {k: fields[k] for k in ("variants", "originalPrice", "dealPrice","discountType",
                                   "discountPercent", "startsAt", "endsAt", "appliesTo")}
    safe["updatedAt"] = utcnow()

    mongo.db.lala_store_deal.update_one({"_id": doc["_id"]}, {"$set": safe})
    updated = mongo.db.lala_store_deal.find_one({"_id": doc["_id"]})
    return JSONResponse({"message": "Deal updated successfully", "deal": _serialize_deal(updated)})


@lalastore_deal_router.delete("/api/lalastore-deal/delete/{deal_id}")
@_handle_errors("Deal delete failed")
def delete_deal(deal_id: str, sellerId: str = ""):
    doc = _find_deal(deal_id)
    if not doc:
        return _err("Deal not found", 404)
    if sellerId != str(doc.get("sellerId")):
        return _err("Not allowed to delete this deal", 403)

    mongo.db.lala_store_product.update_one({"dealId": deal_id}, {"$unset": {"dealId": ""}})
    mongo.db.lala_store_deal.delete_one({"_id": doc["_id"]})
    return JSONResponse({"message": "Deal deleted successfully"})