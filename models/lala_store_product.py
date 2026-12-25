from utils.database import mongo
from utils.images import find_stripped, link_images
from utils import product_images
from utils.product_images import READ_FIELDS as PRODUCT_READ_FIELDS
from datetime import datetime, timezone
import pymongo
from bson import ObjectId
from bson.errors import InvalidId
from models.lala_store_review import LalaStoreReview

# Only "Active" products can be sold. Older products saved before this field
# existed have no status and are treated as Active.
PRODUCT_STATUSES = ("Active", "Draft", "Archived")

# How the seller entered the offer: a percentage or a flat amount (Rs).
# "offer" always holds the percentage; "offerAmount" holds the flat amount
# when offerType is "amount".
OFFER_TYPES = ("percent", "amount")


class LalaStoreProduct:
    def __init__(
        self, seller_id: str, name: str, price, stock,
        mrp=None, offer=None, category: dict = None, description: str = "", 
        image: str = "", images: list = None, specs: list = None, status: str = "Active",
        product_code: str = "", hsn: str = "", barcode: str = "", unit: str = "",
        tax_flow: str = "Without Tax", product_flow: str = "Direct Sale (No Vendor)",
        purchase_price=None, selling_price=None, tax_amount=0,
        gst=0, gst_amount=0, cgst=0, cgst_amount=0, sgst=0, sgst_amount=0,
        igst=0, igst_amount=0, vat=0, vat_amount=0,
        variants: list = None, has_variants: bool = False,
        CreateAt: datetime = None, UpdateAt: datetime = None,
        offer_type: str = "percent", offer_amount=None,
    ):
        self.seller_id = seller_id
        self.name = name
        self.price = price
        self.stock = stock
        self.mrp = mrp
        self.offer = offer
        self.offer_type = offer_type if offer_type in OFFER_TYPES else "percent"
        self.offer_amount = offer_amount
        self.category = category or {}
        self.description = description
        self.image = image
        self.images = images or []
        self.specs = specs or []
        self.status = status if status in PRODUCT_STATUSES else "Active"
        self.product_code = product_code
        self.hsn = hsn
        self.barcode = barcode
        self.unit = unit
        self.tax_flow = tax_flow
        self.product_flow = product_flow
        self.purchase_price = purchase_price
        self.selling_price = selling_price  # price before tax
        self.tax_amount = tax_amount        # total tax added to "price"
        self.gst = gst
        self.gst_amount = gst_amount
        self.cgst = cgst
        self.cgst_amount = cgst_amount
        self.sgst = sgst
        self.sgst_amount = sgst_amount
        self.igst = igst
        self.igst_amount = igst_amount
        self.vat = vat
        self.vat_amount = vat_amount
        self.variants = variants or []
        self.has_variants = bool(has_variants)
        self.CreateAt = CreateAt or datetime.now(timezone.utc)
        self.UpdateAt = UpdateAt

    def json(self):
        return {
            "sellerId": self.seller_id, "name": self.name,
            "price": self.price, "stock": self.stock,
            "mrp": self.mrp, "offer": self.offer,
            "offerType": self.offer_type, "offerAmount": self.offer_amount,
            "category": self.category,
            "description": self.description, "image": self.image, "images": self.images,
            "specs": self.specs, "status": self.status,
            "productCode": self.product_code, "hsn": self.hsn,
            "barcode": self.barcode, "unit": self.unit,
            "taxFlow": self.tax_flow, "productFlow": self.product_flow,
            "purchasePrice": self.purchase_price,
            "sellingPrice": self.selling_price, "taxAmount": self.tax_amount,
            "gst": self.gst, "gstAmount": self.gst_amount,
            "cgst": self.cgst, "cgstAmount": self.cgst_amount,
            "sgst": self.sgst, "sgstAmount": self.sgst_amount,
            "igst": self.igst, "igstAmount": self.igst_amount,
            "vat": self.vat, "vatAmount": self.vat_amount,
            "variants": self.variants,
            "hasVariants": self.has_variants,
            "CreateAt": self.CreateAt, "UpdateAt": self.UpdateAt,
        }

    def save(self):
        # Images go to Cloudflare R2 (<sellerId>/<productId>-<hash>.webp);
        # MongoDB keeps only their keys (r2Images) and URLs (image/images).
        oid = ObjectId()
        values = self.images or ([self.image] if self.image else [])
        keys = product_images.store_images(self.seller_id, oid, values)
        product_images.store_variant_images(self.seller_id, oid, self.variants)
        doc = self.json()
        doc["_id"] = oid
        doc["r2Images"] = keys
        doc["images"] = product_images.product_image_urls(oid, keys)
        doc["image"] = doc["images"][0] if doc["images"] else ""
        return mongo.db.lala_store_product.insert_one(doc)

    @staticmethod
    def _serialize(doc: dict) -> dict:
        doc["_id"] = str(doc["_id"])
        # Images in R2 -> their URLs (r2Images itself is not sent out)
        product_images.apply_r2_urls(doc)
        # base64 product photo (not yet in R2) -> /api/lalastore-image/... URL
        # (before the dates below become text: the URL version uses UpdateAt)
        link_images(doc, "product")
        # Older products have no status: show them as Active
        doc.setdefault("status", "Active")
        # Older products have no offer type: their offer is a percentage
        doc.setdefault("offerType", "percent")
        # Backfill: older products only have a single "image"
        if "images" not in doc or not isinstance(doc.get("images"), list):
            doc["images"] = [doc["image"]] if doc.get("image") else []
        doc.setdefault("image", doc["images"][0] if doc["images"] else [])
        # Backfill: variants for older products
        if "variants" not in doc or not isinstance(doc.get("variants"), list):
            doc["variants"] = []
        doc.setdefault("hasVariants", bool(doc["variants"]))

        for k, v in doc.items():
            if isinstance(v, datetime):
                doc[k] = v.isoformat()
        return doc

    @staticmethod
    def _oid(id_str: str):
        try:
            return ObjectId(id_str)
        except (InvalidId, TypeError):
            return None

    @staticmethod
    def find_all(seller_id: str = None, status: str = None):
        query = {}
        if seller_id:
            query["sellerId"] = seller_id
        # status="Active" also matches older products that have no status field
        if status == "Active":
            query["status"] = {"$nin": ["Draft", "Archived"]}
        elif status in PRODUCT_STATUSES:
            query["status"] = status
        docs = find_stripped(
            "lala_store_product", query, PRODUCT_READ_FIELDS,
            sort=[("CreateAt", pymongo.DESCENDING)],
        )
        products = [LalaStoreProduct._serialize(doc) for doc in docs]
        return LalaStoreReview.attach_to_products(products)

    @staticmethod
    def find_all_shops(
        seller_id: str = None,
        status: str = None,
        limit: int = 25,
        skip: int = 0,
    ):
        query = {}

        if seller_id:
            query["sellerId"] = seller_id

        if status == "Active":
            query["status"] = {"$nin": ["Draft", "Archived"]}
        elif status in PRODUCT_STATUSES:
            query["status"] = status

        # MongoDB pagination, with the base64 photos left in the database
        docs = find_stripped(
            "lala_store_product", query, PRODUCT_READ_FIELDS,
            sort=[("CreateAt", pymongo.DESCENDING)], skip=skip, limit=limit,
        )

        products = [
            LalaStoreProduct._serialize(doc)
            for doc in docs
        ]

        return LalaStoreReview.attach_to_products(products)
        
    @staticmethod
    def find_by_id(product_id: str):
        oid = LalaStoreProduct._oid(product_id)
        if not oid:
            return None
        docs = find_stripped("lala_store_product", {"_id": oid}, PRODUCT_READ_FIELDS, limit=1)
        return LalaStoreProduct._serialize(docs[0]) if docs else None

    # BLOCKED_UPDATE_KEYS = {"_id", "sellerId", "CreateAt"}

    @staticmethod
    def update_product(product_id: str, data: dict) -> bool:
        oid = LalaStoreProduct._oid(product_id)
        if not oid:
            return False

        # --- sanitize ---
        clean = {}
        for k, v in data.items():
            if k == "images":
                if not isinstance(v, list):
                    continue
                clean[k] = [str(i) for i in v if i]
            elif k == "image":
                clean[k] = str(v) if v is not None else ""
            elif k == "specs":
                if isinstance(v, list):
                    clean[k] = [
                        {"label": str(s.get("label", "")), "value": str(s.get("value", ""))}
                        for s in v
                        if isinstance(s, dict)
                    ]
            elif k == "variants":
                if isinstance(v, list):
                    clean[k] = v
            elif k == "hasVariants":
                clean[k] = bool(v)
            elif k == "offerType":
                clean[k] = v if v in OFFER_TYPES else "percent"
            else:
                clean[k] = v

        if "images" in clean:
            clean["image"] = clean["images"][0] if clean["images"] else ""
        elif "image" in clean:
            clean["images"] = [clean["image"]] if clean["image"] else []

        # R2 keys are set only from the images below, never from the request
        clean.pop("r2Images", None)

        # New/changed images -> Cloudflare R2, in the seller's folder
        old = None
        if "images" in clean or "variants" in clean:
            old = mongo.db.lala_store_product.find_one(
                {"_id": oid}, {"sellerId": 1, "r2Images": 1, "variants": 1}
            )
            if not old:
                return False
            seller_id = old.get("sellerId")
            if "images" in clean:
                keys = product_images.store_images(seller_id, oid, clean["images"])
                clean["r2Images"] = keys
                clean["images"] = product_images.product_image_urls(oid, keys)
                clean["image"] = clean["images"][0] if clean["images"] else ""
            if "variants" in clean:
                product_images.store_variant_images(seller_id, oid, clean["variants"])

        clean["UpdateAt"] = datetime.now(timezone.utc)
        result = mongo.db.lala_store_product.update_one(
            {"_id": oid}, {"$set": clean}
        )

        # Remove R2 files this product no longer uses
        if old and result.matched_count:
            now_used = product_images.keys_in({
                "r2Images": clean.get("r2Images", old.get("r2Images")),
                "variants": clean.get("variants", old.get("variants")),
            })
            product_images.delete_keys(product_images.keys_in(old) - now_used)
        return result.matched_count > 0

    @staticmethod
    def decrement_stock(product_id: str, qty: int) -> bool:
        oid = LalaStoreProduct._oid(product_id)
        if not oid:
            return False
        # Draft and Archived products cannot be sold. Products with no status
        # (older ones) still match, so they keep working as Active.
        result = mongo.db.lala_store_product.update_one(
            {
                "_id": oid,
                "stock": {"$gte": qty},
                "status": {"$nin": ["Draft", "Archived"]},
            },
            {"$inc": {"stock": -qty}},
        )
        return result.matched_count > 0

    @staticmethod
    def decrement_variant_stock(product_id: str, variant_id: str, qty: int) -> bool:
        oid = LalaStoreProduct._oid(product_id)
        if not oid:
            return False
        result = mongo.db.lala_store_product.update_one(
            {
                "_id": oid,
                "variants": {
                    "$elemMatch": {
                        "id": variant_id,
                        "stock": {"$gte": qty},
                        "status": {"$nin": ["Draft", "Archived"]},
                    }
                },
            },
            {"$inc": {"variants.$.stock": -qty}},
        )
        if not result.matched_count:
            return False
        doc = mongo.db.lala_store_product.find_one({"_id": oid}, {"variants": 1})
        total = sum(v.get("stock", 0) for v in (doc or {}).get("variants", []))
        mongo.db.lala_store_product.update_one({"_id": oid}, {"$set": {"stock": total}})
        return True
    
    @staticmethod
    def delete_product(product_id: str) -> bool:
        oid = LalaStoreProduct._oid(product_id)
        if not oid:
            return False
        doc = mongo.db.lala_store_product.find_one_and_delete(
            {"_id": oid}, projection={"r2Images": 1, "variants": 1}
        )
        if not doc:
            return False
        # Its images in Cloudflare R2 go too
        product_images.delete_keys(product_images.keys_in(doc))
        return True