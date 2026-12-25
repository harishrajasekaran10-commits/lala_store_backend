from typing import Optional
import re
from utils.database import mongo
from typing import List
from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from starlette.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from models.lala_store_product import LalaStoreProduct, PRODUCT_STATUSES
from models.lala_store_favourite import LalaStoreFavourite
from models.lala_store_review import LalaStoreReview
from routers.lalastore_favourite import _get_customer_id
from utils.request import json_body
from utils.images import link_images
from utils import product_images
from utils.product_images import READ_FIELDS as PRODUCT_READ_FIELDS
from fastapi import APIRouter, Query
from typing import Optional
from fastapi import APIRouter, Query
from models.variants import normalize_variants
from bson import ObjectId
import math, decimal, datetime, logging
from bson import ObjectId, Decimal128
logger = logging.getLogger(__name__)
from fastapi.encoders import jsonable_encoder
from models.stock_notifier import StockNotifier

lalastore_product_router = APIRouter()


def _clean(v):
    if isinstance(v, ObjectId): return str(v)
    if isinstance(v, (datetime.datetime, datetime.date)): return v.isoformat()
    if isinstance(v, Decimal128): return float(v.to_decimal())
    if isinstance(v, decimal.Decimal): return float(v)
    if isinstance(v, (bytes, bytearray)): return ""
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)): return 0
    if isinstance(v, dict): return {k: _clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)): return [_clean(x) for x in v]
    return v


def _utcnow():
    return datetime.datetime.now(datetime.timezone.utc)


def _decorate_with_deal(product: dict, now=None) -> dict:
    if now is None:
        now = _utcnow()

    pid = str(product.get("_id", ""))
    deal = None

    if pid:
        deal = mongo.db.lala_store_deal.find_one({
            "productId": pid,
            "enabled": True,
            "startsAt": {"$lte": now},
            "endsAt": {"$gte": now},
        })

    out = dict(product)
    out["_id"] = pid
    out.setdefault("id", pid)

    if deal:
        applies_to = deal.get("appliesTo", "product")

        if applies_to == "variants" and deal.get("variants"):
            deal_variants = {v["variantId"]: v for v in deal["variants"]}
            new_variants = []
            for v in (out.get("variants") or []):
                vid = str(v.get("id") or "")
                if vid in deal_variants:
                    dv = deal_variants[vid]
                    nv = dict(v)
                    nv["originalPrice"] = nv.get("price", 0)
                    nv["price"] = dv["dealPrice"]
                    nv["effectivePrice"] = dv["dealPrice"]
                    nv["isDeal"] = True
                    nv["discountPercent"] = dv["discountPercent"]
                    new_variants.append(nv)
                else:
                    new_variants.append(v)
            out["variants"] = new_variants

            out["price"] = min(
                (dv["dealPrice"] for dv in deal["variants"]),
                default=out.get("price", 0),
            )
            out["effectivePrice"] = out["price"]
        else:
            original_price = out.get("price", 0)
            out["price"] = deal.get("dealPrice", original_price)
            out["mrp"] = original_price
            out["effectivePrice"] = out.get("price", 0)

        out["isDeal"] = True
        out["dealId"] = deal.get("dealId", "")
        out["dealAppliesTo"] = applies_to
        out["discountPercent"] = deal.get("discountPercent", 0)
        ends = deal.get("endsAt")
        out["dealEndsAt"] = ends.isoformat() if isinstance(ends, datetime.datetime) else ends
    else:
        out["effectivePrice"] = out.get("price", 0)
        out["isDeal"] = False

    return out

def _decorate_list(products: list, now=None) -> list:
    if not products:
        return products
    now = now or _utcnow()
    return [_decorate_with_deal(p, now) for p in products]


@lalastore_product_router.post('/api/lalastore-product/save')
def create_lalastore_product(data: dict = Depends(json_body)):
    try:
        seller_id = data.get("sellerId")
        if not seller_id or not data.get("name"):
            return JSONResponse({'message': 'sellerId and name are required'}, status_code=400)

        category_data = data.get("category", {})
        
        if category_data and not isinstance(category_data, dict):
            return JSONResponse({'message': 'category must be a JSON object'}, status_code=400)
        
        try:
            variants = normalize_variants(data.get("variants"))
        except ValueError as e:
            return JSONResponse({'message': str(e)}, status_code=400)
        has_variants = bool(variants)

        # If it has variants, the product-level price/stock are DERIVED
        if has_variants:
            price = min(v["price"] for v in variants)
            stock = sum(v["stock"] for v in variants)
            first = variants[0]
            mrp = first.get("mrp")
            offer = first.get("offer")
            offer_type = first.get("offerType") or "percent"
            offer_amount = first.get("offerAmount")
            selling_price = first.get("sellingPrice")
            tax_amount = first.get("taxAmount", 0)
            unit = first.get("unit", "")
            barcode = ""
        else:
            if data.get("price") is None:
                return JSONResponse({'message': 'price is required when there are no variants'}, status_code=400)
            price = data["price"]
            stock = data.get("stock", 0)
            mrp = data.get("mrp")
            offer = data.get("offer")
            offer_type = data.get("offerType") or "percent"
            offer_amount = data.get("offerAmount")
            selling_price = data.get("sellingPrice")
            tax_amount = data.get("taxAmount", 0)
            unit = data.get("unit", "")
            barcode = data.get("barcode", "")

        if offer_type not in ("percent", "amount"):
            offer_type = "percent"

        status = data.get("status") or "Active"
        if status not in PRODUCT_STATUSES:
            return JSONResponse({'message': 'invalid status'}, status_code=400)

        # image handling (unchanged)
        images = data.get("images")
        if images is not None:
            if not isinstance(images, list):
                return JSONResponse({'message': 'images must be an array'}, status_code=400)
            images = [str(i) for i in images if i]
            image = images[0] if images else (data.get("image") or "")
        else:
            image = data.get("image") or ""
            images = [image] if image else []

        product = LalaStoreProduct(
            seller_id=seller_id, name=data.get("name"),
            price=price, stock=stock,
            mrp=mrp, offer=offer,
            offer_type=offer_type, offer_amount=offer_amount,
            category=category_data, 
            description=data.get("description", ""),
            image=image, images=images, specs=data.get("specs", []),
            status=status,
            product_code=data.get("productCode", ""), hsn=data.get("hsn", ""),
            barcode=barcode, unit=unit,
            tax_flow=data.get("taxFlow", "Without Tax"),
            product_flow=data.get("productFlow", "Direct Sale (No Vendor)"),
            purchase_price=data.get("purchasePrice"),
            selling_price=selling_price, tax_amount=tax_amount,
            gst=data.get("gst", 0), gst_amount=data.get("gstAmount", 0),
            cgst=data.get("cgst", 0), cgst_amount=data.get("cgstAmount", 0),
            sgst=data.get("sgst", 0), sgst_amount=data.get("sgstAmount", 0),
            igst=data.get("igst", 0), igst_amount=data.get("igstAmount", 0),
            vat=data.get("vat", 0), vat_amount=data.get("vatAmount", 0),
            variants=variants, has_variants=has_variants,
        )
        result = product.save()
        return JSONResponse({'message': 'Product created', 'id': str(result.inserted_id)}, status_code=201)
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)

# Image files (JPEG, PNG, GIF, BMP, TIFF, WebP, AVIF, HEIC...) -> WebP in
# Cloudflare R2, in the seller's folder: <sellerId>/img-<hash>.webp
#   POST /api/lalastore-product/upload-image   (multipart/form-data)
#     sellerId: <shop id>
#     files:    one or more image files (or a single "file")
#   -> {"images": [{"key", "url", "name"}], "urls": [...]}
# Put the returned urls into "images" (or a variant's "image") when calling
# /api/lalastore-product/save or /update/<id>; MongoDB stores only the link.
@lalastore_product_router.post('/api/lalastore-product/upload-image')
async def upload_product_images(
    sellerId: str = Form(...),
    files: List[UploadFile] = File(None),
    file: Optional[UploadFile] = File(None),
):
    uploads = [f for f in (files or []) + ([file] if file else []) if f and f.filename]
    if not uploads:
        return JSONResponse({'message': 'Send at least one image file'}, status_code=400)
    if len(uploads) > product_images.MAX_UPLOAD_FILES:
        return JSONResponse(
            {'message': f'At most {product_images.MAX_UPLOAD_FILES} images per upload'},
            status_code=400,
        )
    results = []
    try:
        for f in uploads:
            # read one byte past the limit so oversized files are rejected
            data = await f.read(product_images.MAX_UPLOAD_BYTES + 1)
            stored = await run_in_threadpool(
                product_images.upload_image_file, sellerId, f.filename, data
            )
            results.append({**stored, "name": f.filename})
    except product_images.ImageUploadError as e:
        # keep R2 clean: drop the files of this request that did get stored
        product_images.delete_keys(r["key"] for r in results)
        return JSONResponse({'message': str(e)}, status_code=400)
    except Exception as e:
        product_images.delete_keys(r["key"] for r in results)
        logger.exception("Product image upload failed")
        return JSONResponse({'message': 'Image upload failed', 'error': str(e)}, status_code=500)
    return JSONResponse(
        {'images': results, 'urls': [r["url"] for r in results]}, status_code=201
    )


def _list_products(seller_id, status=None):
    if status and status not in PRODUCT_STATUSES:
        return JSONResponse(
            {'message': f"status must be one of: {', '.join(PRODUCT_STATUSES)}"},
            status_code=400,
        )
    try:
        products = LalaStoreProduct.find_all(seller_id, status)
        products = _decorate_list(products)
        cleaned = _clean(products)

        return JSONResponse(cleaned)
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# The seller id is optional.
#   /api/lalastore-product                 -> all products (shop page)
#   /api/lalastore-product?sellerId=<id>   -> one seller's products
# Old paths, kept so already-deployed frontends keep working:
#   /api/lalastore-product/list[/]?sellerId=<id>
#   /api/lalastore-product/list/<id>
# Optional ?status=Active|Draft|Archived filters the list. Public pages (shop,
# company profile) ask for status=Active; the seller dashboard asks for all.
# Every product carries its "status" in the response.
@lalastore_product_router.get('/api/lalastore-product')
@lalastore_product_router.get('/api/lalastore-product/list')
@lalastore_product_router.get('/api/lalastore-product/list/')
def list_lalastore_products(sellerId: Optional[str] = None, status: Optional[str] = None):
    return _list_products(sellerId, status)


@lalastore_product_router.get('/api/lalastore-product/list/{id}')
def list_lalastore_products_by_seller(id: str, status: Optional[str] = None):
    return _list_products(id, status)


def _list_all_products(
    seller_id,
    status=None,
    limit=25,
    skip=0,
    request: Request = None,
):
    if status and status not in PRODUCT_STATUSES:
        return JSONResponse(
            {
                "message": f"status must be one of: {', '.join(PRODUCT_STATUSES)}"
            },
            status_code=400
        )

    try:
        products = LalaStoreProduct.find_all_shops(
            seller_id=seller_id,
            status=status,
            limit=limit,
            skip=skip
        )

        customer_id = _get_customer_id(request) if request is not None else None
        products = LalaStoreFavourite.attach_to_products(products, customer_id)

        products = _decorate_list(products)
        cleaned = _clean({
            "products": products,
            "limit": limit,
            "skip": skip,
            "count": len(products),
            "hasMore": len(products) == limit
        })

        return JSONResponse(cleaned)

    except Exception as e:
        return JSONResponse(
            {
                "message": "An error occurred",
                "error": str(e)
            },
            status_code=500
        )


@lalastore_product_router.get("/api/lalastore-product/all-list")
@lalastore_product_router.get("/api/lalastore-product/all-list/", include_in_schema=False)
def list_all_lalastore_products(
    request: Request,
    sellerId: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = Query(25, ge=1, le=100),
    skip: int = Query(0, ge=0),
):
    return _list_all_products(
        sellerId,
        status,
        limit,
        skip,
        request
    )

@lalastore_product_router.get('/api/lalastore-product/get/{product_id}')
def get_lalastore_product(product_id: str):
    try:
        product = LalaStoreProduct.find_by_id(product_id)
        if not product:
            return JSONResponse({'message': 'Product not found'}, status_code=404)

        # Same review data the list endpoints attach, so the product page shows reviews
        product = LalaStoreReview.attach_to_products([product])[0]
        decorated = _decorate_with_deal(product)
        cleaned = _clean(decorated)

        return JSONResponse(cleaned)
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_product_router.put('/api/lalastore-product/update/{product_id}')
def update_lalastore_product(product_id: str, payload: dict = Depends(json_body)):
    try:
        if "status" in payload and payload["status"] not in PRODUCT_STATUSES:
            return JSONResponse({'message': 'invalid status'}, status_code=400)

        if "variants" in payload:
            try:
                payload["variants"] = normalize_variants(payload["variants"])
            except ValueError as e:
                return JSONResponse({'message': str(e)}, status_code=400)
            payload["hasVariants"] = bool(payload["variants"])
            if payload["hasVariants"]:
                vs = payload["variants"]
                payload["price"] = min(v["price"] for v in vs)
                payload["stock"] = sum(v["stock"] for v in vs)

        if "images" in payload:
            if not isinstance(payload["images"], list):
                return JSONResponse({'message': 'images must be an array'}, status_code=400)
            payload["images"] = [str(i) for i in payload["images"] if i]
            payload["image"] = payload["images"][0] if payload["images"] else ""
        elif "image" in payload:
            img = payload["image"] or ""
            payload["images"] = [img] if img else []

        updated = LalaStoreProduct.update_product(product_id, payload)
        if not updated:
            return JSONResponse({'message': 'Product not found'}, status_code=404)
        if "stock" in payload:
            try:
                new_stock = int(payload["stock"])
            except (TypeError, ValueError):
                new_stock = 0
            if new_stock > 0:
                product = LalaStoreProduct.find_by_id(product_id)
                name = (product or {}).get("name", "your product")
                StockNotifier.check_and_notify(product_id, new_stock, name)
        return JSONResponse({'message': 'Product updated successfully'})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)

@lalastore_product_router.delete('/api/lalastore-product/delete/{product_id}')
def delete_lalastore_product(product_id: str):
    try:
        deleted = LalaStoreProduct.delete_product(product_id)
        if not deleted:
            return JSONResponse({'message': 'Product not found'}, status_code=404)
        return JSONResponse({'message': 'Product deleted successfully'})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)
    
    
@lalastore_product_router.post('/api/lalastore-admin/products')
def admin_products_page(data: dict = Depends(json_body)):
    try:
        def _int(v, default):
            try:
                return int(v)
            except (TypeError, ValueError):
                return default

        page = max(_int(data.get("page"), 1), 1)
        limit = min(max(_int(data.get("limit"), 10), 1), 100)
        search = str(data.get("search") or "").strip()
        category = str(data.get("category") or "All")
        status = str(data.get("status") or "All")
        seller_id = str(data.get("sellerId") or "")

        q: dict = {}
        and_list = []
        if seller_id:
            q["sellerId"] = seller_id
        if category != "All":
            and_list.append({"$or": [{"category": category}, {"category.main": category}]})
        if status != "All" and status in PRODUCT_STATUSES:
            q["status"] = status

        shops_col = mongo.db.lala_store_shop
        if search:
            rx = {"$regex": re.escape(search), "$options": "i"}
            ors = [{"name": rx}, {"productCode": rx}, {"barcode": rx}, {"hsn": rx},
                   {"category": rx}, {"category.main": rx}, {"category.sub1": rx}]
            shop_ids = [str(x["_id"]) for x in shops_col.find({"shop": rx}, {"_id": 1}).limit(200)]
            if shop_ids:
                ors.append({"sellerId": {"$in": shop_ids}})
            and_list.append({"$or": ors})
        if and_list:
            q["$and"] = and_list

        col = mongo.db.lala_store_product   # use your real collection name
        total = col.count_documents(q)
        # Images: R2 URLs, or /api/lalastore-image URLs for base64 not yet in R2
        items = list(col.aggregate([
            {"$match": q}, {"$sort": {"_id": -1}},
            {"$skip": (page - 1) * limit}, {"$limit": limit},
            {"$addFields": PRODUCT_READ_FIELDS},
        ]))
        for p in items:
            product_images.apply_r2_urls(p)
            link_images(p, "product")

        # shop names only for the shops on this page
        oids = [ObjectId(i) for i in {str(p.get("sellerId", "")) for p in items} if ObjectId.is_valid(i)]
        names = {
            str(s["_id"]): s.get("shop") or s.get("shopName") or "-"
            for s in shops_col.find({"_id": {"$in": oids}}, {"shop": 1, "shopName": 1})
        }
        for p in items:
            p["id"] = str(p.pop("_id"))
            p["shopName"] = names.get(str(p.get("sellerId", "")), "-")

        cats = set(c for c in col.distinct("category") if c and isinstance(c, str))
        cats |= set(c for c in col.distinct("category.main") if c and isinstance(c, str))
        categories = sorted(cats)
        return JSONResponse(_clean({"data": items, "total": total, "categories": categories}))
    
    except Exception as e:
        logger.exception("Admin products page failed")
        return JSONResponse({'message': f'Failed to load products: {e}'}, status_code=500)

@lalastore_product_router.get('/api/lalastore-product/count')
def count_lalastore_products(
    sellerId: Optional[str] = None,
    status: Optional[str] = None,
):
    try:
        if status and status not in PRODUCT_STATUSES:
            return JSONResponse(
                {'message': f"status must be one of: {', '.join(PRODUCT_STATUSES)}"},
                status_code=400,
            )

        q = {}
        if sellerId:
            q["sellerId"] = sellerId
        if status:
            q["status"] = status

        count = mongo.db.lala_store_product.count_documents(q)
        return JSONResponse({'count': count})

    except Exception as e:
        logger.exception("Product count failed")
        return JSONResponse(
            {'message': 'An error occurred', 'error': str(e)},
            status_code=500,
        )