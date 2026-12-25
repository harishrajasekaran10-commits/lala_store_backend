
from datetime import datetime, timezone

from bson import ObjectId
from bson.errors import InvalidId
from pymongo.errors import DuplicateKeyError

from utils.database import mongo


class LalaStoreReview:
    _indexes_ready = False

    @staticmethod
    def ensure_indexes():
        if LalaStoreReview._indexes_ready:
            return

        mongo.db.lala_store_reviews.create_index(
            [("productId", 1), ("customerId", 1)],
            unique=True,
            name="unique_customer_product_review",
        )

        mongo.db.lala_store_reviews.create_index(
            [("productId", 1), ("createdAt", -1)],
            name="product_reviews",
        )

        LalaStoreReview._indexes_ready = True

    @staticmethod
    def _oid(review_id: str):
        try:
            return ObjectId(review_id)
        except (InvalidId, TypeError):
            return None

    @staticmethod
    def serialize(doc: dict) -> dict:
        if not doc:
            return None

        return {
            "id": str(doc["_id"]),
            "productId": doc.get("productId"),
            "customerId": doc.get("customerId"),
            "rating": doc.get("rating"),
            "review": doc.get("review", ""),
            "createdAt": (
                doc["createdAt"].isoformat()
                if doc.get("createdAt") else None
            ),
            "updatedAt": (
                doc["updatedAt"].isoformat()
                if doc.get("updatedAt") else None
            ),
        }

    @staticmethod
    def create(product_id: str, customer_id: str, rating: int, review: str = ""):
        LalaStoreReview.ensure_indexes()

        now = datetime.now(timezone.utc)

        document = {
            "productId": product_id,
            "customerId": customer_id,
            "rating": rating,
            "review": review,
            "createdAt": now,
            "updatedAt": None,
        }

        try:
            result = mongo.db.lala_store_reviews.insert_one(document)
            document["_id"] = result.inserted_id
            return LalaStoreReview.serialize(document)
        except DuplicateKeyError:
            return None

    @staticmethod
    def find_by_product(product_id: str):
        LalaStoreReview.ensure_indexes()

        docs = mongo.db.lala_store_reviews.find(
            {"productId": product_id}
        ).sort("createdAt", -1)

        return [LalaStoreReview.serialize(doc) for doc in docs]

    @staticmethod
    def find_by_customer(product_id: str, customer_id: str):
        LalaStoreReview.ensure_indexes()

        doc = mongo.db.lala_store_reviews.find_one({
            "productId": product_id,
            "customerId": customer_id,
        })

        return LalaStoreReview.serialize(doc) if doc else None

    @staticmethod
    def update(review_id: str, customer_id: str, data: dict) -> bool:
        LalaStoreReview.ensure_indexes()

        oid = LalaStoreReview._oid(review_id)
        if not oid:
            return False

        update_data = {}

        if "rating" in data:
            update_data["rating"] = data["rating"]

        if "review" in data:
            update_data["review"] = data["review"]

        if not update_data:
            return False

        update_data["updatedAt"] = datetime.now(timezone.utc)

        result = mongo.db.lala_store_reviews.update_one(
            {
                "_id": oid,
                "customerId": customer_id,
            },
            {"$set": update_data},
        )

        return result.matched_count > 0

    @staticmethod
    def delete(review_id: str, customer_id: str) -> bool:
        LalaStoreReview.ensure_indexes()

        oid = LalaStoreReview._oid(review_id)
        if not oid:
            return False

        result = mongo.db.lala_store_reviews.delete_one({
            "_id": oid,
            "customerId": customer_id,
        })

        return result.deleted_count > 0

    @staticmethod
    def summary(product_id: str) -> dict:
        LalaStoreReview.ensure_indexes()

        result = list(
            mongo.db.lala_store_reviews.aggregate([
                {"$match": {"productId": product_id}},
                {
                    "$group": {
                        "_id": None,
                        "averageRating": {"$avg": "$rating"},
                        "totalReviews": {"$sum": 1},
                    }
                },
            ])
        )

        if not result:
            return {
                "productId": product_id,
                "averageRating": 0,
                "totalReviews": 0,
            }

        avg = result[0].get("averageRating")
        return {
            "productId": product_id,
            "averageRating": round(float(avg), 2) if avg is not None else 0,
            "totalReviews": int(result[0].get("totalReviews") or 0),
        }

    
    @staticmethod
    def attach_to_products(products: list) -> list:
        """
        Attach reviews and review summary to a batch of products.
        Uses one MongoDB aggregation for the entire product list.
        """
        if not products:
            return products

        product_ids = [
            str(product.get("_id") or product.get("id"))
            for product in products
            if product.get("_id") or product.get("id")
        ]

        if not product_ids:
            return products

        LalaStoreReview.ensure_indexes()

        result = mongo.db.lala_store_reviews.aggregate([
            {
                "$match": {
                    "productId": {"$in": product_ids}
                }
            },
            {
                "$sort": {
                    "createdAt": -1
                }
            },
            {
                "$group": {
                    "_id": "$productId",
                    "averageRating": {"$avg": "$rating"},
                    "totalReviews": {"$sum": 1},
                    "reviews": {"$push": "$$ROOT"}
                }
            }
        ])

        review_data = {}

        for item in result:
            product_id = item["_id"]

            review_data[product_id] = {
                "reviews": [
                    LalaStoreReview.serialize(review)
                    for review in item.get("reviews", [])
                ],
                "reviewSummary": {
                    "productId": product_id,
                    "averageRating": round(
                        float(item.get("averageRating") or 0), 2
                    ),
                    "totalReviews": int(item.get("totalReviews") or 0)
                }
            }

        for product in products:
            product_id = str(product.get("_id") or product.get("id") or "")

            data = review_data.get(product_id)

            product["reviews"] = data["reviews"] if data else []

            product["reviewSummary"] = (
                data["reviewSummary"]
                if data
                else {
                    "productId": product_id,
                    "averageRating": 0,
                    "totalReviews": 0
                }
            )

        return products
