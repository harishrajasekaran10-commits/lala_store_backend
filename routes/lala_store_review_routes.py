
from fastapi import APIRouter, Request, Depends
from fastapi.responses import JSONResponse

from models.lala_store_review import LalaStoreReview
from models.lala_store_customer_auth import LalaStoreCustomerSession
from models.lala_store_product import LalaStoreProduct
from utils.database import mongo
from utils.request import json_body


lalastore_review_router = APIRouter()


# ---------------------------------------------------------
# CUSTOMER SESSION AUTHENTICATION
# Reuses the existing customer session mechanism.
# ---------------------------------------------------------

def _token(request: Request) -> str:
    header = request.headers.get("Authorization", "")
    return header[7:].strip() if header.startswith("Bearer ") else ""


def _get_customer_session(request: Request):
    return LalaStoreCustomerSession.find(_token(request))


# ---------------------------------------------------------
# VALIDATION HELPERS
# ---------------------------------------------------------

def _valid_rating(rating):
    return (
        isinstance(rating, int)
        and not isinstance(rating, bool)
        and 1 <= rating <= 5
    )


def _valid_review(review):
    return isinstance(review, str) and len(review) <= 2000


def _has_delivered_purchase(customer_id: str, product_id: str) -> bool:
    """
    A customer can review a product only if they have
    an order containing that product with Delivered status.
    """

    orders = mongo.db.lala_store_order.find(
        {
            "customerId": customer_id,
            "status": "Delivered",
        },
        {"lines": 1},
    )

    for order in orders:
        for line in order.get("lines", []):
            purchased_product_id = str(
                (line or {}).get("productId") or ""
            ).strip()

            if purchased_product_id == product_id:
                return True

    return False


# ---------------------------------------------------------
# ADD REVIEW
# POST /api/lalastore-review/add
# ---------------------------------------------------------

@lalastore_review_router.post("/api/lalastore-review/add")
def add_lalastore_review(
    request: Request,
    data: dict = Depends(json_body),
):
    try:
        session = _get_customer_session(request)

        if not session:
            return JSONResponse(
                {"message": "Please log in again"},
                status_code=401,
            )

        customer_id = session["customerId"]

        product_id = str(data.get("productId") or "").strip()
        rating = data.get("rating")
        review = data.get("review", "")

        if not product_id:
            return JSONResponse(
                {"message": "productId is required"},
                status_code=400,
            )

        if not _valid_rating(rating):
            return JSONResponse(
                {"message": "Rating must be an integer between 1 and 5"},
                status_code=400,
            )

        if not _valid_review(review):
            return JSONResponse(
                {"message": "Review must be text with a maximum of 2000 characters"},
                status_code=400,
            )

        product = LalaStoreProduct.find_by_id(product_id)

        if not product:
            return JSONResponse(
                {"message": "Product not found"},
                status_code=404,
            )

        if not _has_delivered_purchase(customer_id, product_id):
            return JSONResponse(
                {
                    "message": "You can review this product only after it has been delivered"
                },
                status_code=403,
            )

        result = LalaStoreReview.create(
            product_id=product_id,
            customer_id=customer_id,
            rating=rating,
            review=review.strip(),
        )

        if not result:
            return JSONResponse(
                {"message": "You have already reviewed this product"},
                status_code=409,
            )

        return JSONResponse(
            {
                "message": "Review submitted successfully",
                "review": result,
            },
            status_code=201,
        )

    except Exception as e:
        return JSONResponse(
            {"message": "An error occurred", "error": str(e)},
            status_code=500,
        )


# ---------------------------------------------------------
# GET PRODUCT REVIEWS
# GET /api/lalastore-review/product/{product_id}
# Public endpoint
# ---------------------------------------------------------

@lalastore_review_router.get(
    "/api/lalastore-review/product/{product_id}"
)
def get_lalastore_product_reviews(product_id: str):
    product_id = (product_id or "").strip()

    if not product_id:
        return JSONResponse(
            {"message": "productId is required"},
            status_code=400,
        )

    try:
        reviews = LalaStoreReview.find_by_product(product_id)

        return JSONResponse({
            "productId": product_id,
            "totalReviews": len(reviews),
            "reviews": reviews,
        })

    except Exception as e:
        return JSONResponse(
            {"message": "An error occurred", "error": str(e)},
            status_code=500,
        )

# ---------------------------------------------------------
# UPDATE OWN REVIEW
# PUT /api/lalastore-review/update/{review_id}
# ---------------------------------------------------------

@lalastore_review_router.put(
    "/api/lalastore-review/update/{review_id}"
)
def update_lalastore_review(
    review_id: str,
    request: Request,
    data: dict = Depends(json_body),
):
    try:
        session = _get_customer_session(request)

        if not session:
            return JSONResponse(
                {"message": "Please log in again"},
                status_code=401,
            )

        customer_id = session["customerId"]

        if not data or not any(
            key in data for key in ("rating", "review")
        ):
            return JSONResponse(
                {"message": "Provide rating or review to update"},
                status_code=400,
            )

        if "rating" in data and not _valid_rating(data["rating"]):
            return JSONResponse(
                {"message": "Rating must be an integer between 1 and 5"},
                status_code=400,
            )

        if "review" in data and not _valid_review(data["review"]):
            return JSONResponse(
                {"message": "Review must be text with a maximum of 2000 characters"},
                status_code=400,
            )

        if "review" in data:
            data["review"] = data["review"].strip()

        updated = LalaStoreReview.update(
            review_id,
            customer_id,
            data,
        )

        if not updated:
            return JSONResponse(
                {
                    "message": "Review not found or you are not authorized to update it"
                },
                status_code=404,
            )

        return JSONResponse({
            "message": "Review updated successfully",
        })

    except Exception as e:
        return JSONResponse(
            {"message": "An error occurred", "error": str(e)},
            status_code=500,
        )


# ---------------------------------------------------------
# DELETE OWN REVIEW
# DELETE /api/lalastore-review/delete/{review_id}
# ---------------------------------------------------------

@lalastore_review_router.delete(
    "/api/lalastore-review/delete/{review_id}"
)
def delete_lalastore_review(
    review_id: str,
    request: Request,
):
    try:
        session = _get_customer_session(request)

        if not session:
            return JSONResponse(
                {"message": "Please log in again"},
                status_code=401,
            )

        customer_id = session["customerId"]

        deleted = LalaStoreReview.delete(
            review_id,
            customer_id,
        )

        if not deleted:
            return JSONResponse(
                {
                    "message": "Review not found or you are not authorized to delete it"
                },
                status_code=404,
            )

        return JSONResponse({
            "message": "Review deleted successfully",
        })

    except Exception as e:
        return JSONResponse(
            {"message": "An error occurred", "error": str(e)},
            status_code=500,
        )



# ---------------------------------------------------------
# GET PRODUCT RATING SUMMARY
# GET /api/lalastore-review/summary/{product_id}
# Public endpoint
# ---------------------------------------------------------

@lalastore_review_router.get(
    "/api/lalastore-review/summary/{product_id}"
)
def get_lalastore_review_summary(product_id: str):
    product_id = (product_id or "").strip()

    if not product_id:
        return JSONResponse(
            {"message": "productId is required"},
            status_code=400,
        )

    try:
        summary = LalaStoreReview.summary(product_id)

        return JSONResponse(summary)

    except Exception as e:
        return JSONResponse(
            {"message": "An error occurred", "error": str(e)},
            status_code=500,
        )