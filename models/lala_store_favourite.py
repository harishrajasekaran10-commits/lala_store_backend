from datetime import datetime, timezone
from bson import ObjectId
from bson.errors import InvalidId
from pymongo.errors import DuplicateKeyError, OperationFailure
from utils.database import mongo


class LalaStoreFavourite:
    """
    Collection: lala_store_favourites

    Document:
        {
            "_id":        ObjectId,
            "productId":  str,   # LalaStoreProduct._id as string
            "customerId": str,   # LalaStoreCustomer._id as string
            "createdAt":  datetime (UTC)
        }

    Indexes:
        - unique (productId, customerId)  name=unique_customer_product_favourite
        - (customerId, createdAt desc)   name=customer_favourites

    Every id that is stored or queried as a string is normalised with str(...)
    so the collection never mixes ObjectId and str values.
    """

    _indexes_ready = False

    # ---------------- indexes ----------------
    @staticmethod
    def ensure_indexes():
        """Idempotent and race-safe: safe to call on every request."""
        if LalaStoreFavourite._indexes_ready:
            return
        # Set BEFORE creating the indexes so concurrent callers do not race.
        LalaStoreFavourite._indexes_ready = True
        try:
            mongo.db.lala_store_favourites.create_index(
                [("productId", 1), ("customerId", 1)],
                unique=True,
                name="unique_customer_product_favourite",
            )
            mongo.db.lala_store_favourites.create_index(
                [("customerId", 1), ("createdAt", -1)],
                name="customer_favourites",
            )
        except OperationFailure:
            # Index already exists (possibly created by another worker) — keep going.
            pass
        except Exception:
            # Let the next call retry index creation.
            LalaStoreFavourite._indexes_ready = False
            raise

    # ---------------- helpers ----------------
    @staticmethod
    def _serialize(doc: dict) -> dict | None:
        """Exactly { id, productId, customerId, createdAt }."""
        if not doc:
            return None
        return {
            "id": str(doc["_id"]),
            "productId": doc.get("productId"),
            "customerId": doc.get("customerId"),
            "createdAt": (
                doc["createdAt"].isoformat() if doc.get("createdAt") else None
            ),
        }

    # ---------------- writes ----------------
    @staticmethod
    def create(product_id: str, customer_id: str) -> tuple[dict | None, str]:
        """
        Returns (favourite_doc, status):
            ("created"   → favourite_doc is the serialized document)
            ("duplicate" → favourite_doc is None, unique index already has it)
        Raises on unexpected DB errors.
        """
        LalaStoreFavourite.ensure_indexes()

        document = {
            "productId": str(product_id),
            "customerId": str(customer_id),
            "createdAt": datetime.now(timezone.utc),
        }

        try:
            result = mongo.db.lala_store_favourites.insert_one(document)
        except DuplicateKeyError:
            return None, "duplicate"

        document["_id"] = result.inserted_id
        return LalaStoreFavourite._serialize(document), "created"

    @staticmethod
    def delete_by_product(product_id: str, customer_id: str) -> bool:
        """Remove one customer's favourite for a product. False when not found."""
        LalaStoreFavourite.ensure_indexes()
        result = mongo.db.lala_store_favourites.delete_one({
            "productId": str(product_id),
            "customerId": str(customer_id),
        })
        return result.deleted_count > 0

    @staticmethod
    def delete(favourite_id: str, customer_id: str) -> bool:
        """Delete by favourite _id, scoped to the owning customer."""
        LalaStoreFavourite.ensure_indexes()
        try:
            oid = ObjectId(favourite_id)
        except (InvalidId, TypeError):
            return False

        result = mongo.db.lala_store_favourites.delete_one({
            "_id": oid,
            "customerId": str(customer_id),
        })
        return result.deleted_count > 0

    # ---------------- reads ----------------
    @staticmethod
    def find_by_customer(customer_id: str) -> list[dict]:
        """Newest first (createdAt desc)."""
        LalaStoreFavourite.ensure_indexes()
        docs = mongo.db.lala_store_favourites.find(
            {"customerId": str(customer_id)}
        ).sort("createdAt", -1)
        return [LalaStoreFavourite._serialize(d) for d in docs]

    @staticmethod
    def is_favourite(product_id: str, customer_id: str) -> bool:
        LalaStoreFavourite.ensure_indexes()
        doc = mongo.db.lala_store_favourites.find_one(
            {"productId": str(product_id), "customerId": str(customer_id)},
            {"_id": 1},
        )
        return bool(doc)

    @staticmethod
    def count_by_customer(customer_id: str) -> int:
        LalaStoreFavourite.ensure_indexes()
        return mongo.db.lala_store_favourites.count_documents(
            {"customerId": str(customer_id)}
        )

    # ---------------- bulk attach ----------------
    @staticmethod
    def attach_to_products(
        products: list[dict], customer_id: str | None = None
    ) -> list[dict]:
        """
        Set product["isFavourite"] on every product dict using ONE query.
        No customer (logged out) → every product gets False.
        """
        if not products:
            return products

        product_ids = [
            str(p.get("_id") or p.get("id"))
            for p in products
            if p.get("_id") or p.get("id")
        ]

        if not product_ids or not customer_id:
            for p in products:
                p["isFavourite"] = False
            return products

        LalaStoreFavourite.ensure_indexes()

        cursor = mongo.db.lala_store_favourites.find(
            {
                "customerId": str(customer_id),
                "productId": {"$in": product_ids},
            },
            {"productId": 1, "_id": 0},
        )
        favourite_ids = {doc["productId"] for doc in cursor}

        for p in products:
            pid = str(p.get("_id") or p.get("id") or "")
            p["isFavourite"] = pid in favourite_ids

        return products
