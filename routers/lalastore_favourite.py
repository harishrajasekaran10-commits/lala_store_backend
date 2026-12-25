from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from models.lala_store_customer_auth import LalaStoreCustomerSession
from models.lala_store_favourite import LalaStoreFavourite
from models.lala_store_product import LalaStoreProduct
from utils.request import json_body


lalastore_favourite_router = APIRouter()


# ---------------- helpers ----------------
def _token(request: Request) -> str:
    """Raw bearer token from the Authorization header ('' when absent)."""
    header = request.headers.get("Authorization", "")
    return header[7:].strip() if header.startswith("Bearer ") else ""


def _get_customer_id(request: Request) -> str | None:
    """Logged-in customer id, or None when the session is missing/expired."""
    session = LalaStoreCustomerSession.find(_token(request))
    if not session:
        return None
    customer_id = str(session.get("customerId") or "").strip()
    return customer_id or None


def _unauthorized() -> JSONResponse:
    return JSONResponse({"message": "Please log in again"}, status_code=401)


def _bad_request(message: str) -> JSONResponse:
    return JSONResponse({"message": message}, status_code=400)


def _not_found(message: str) -> JSONResponse:
    return JSONResponse({"message": message}, status_code=404)


def _server_error(error: Exception) -> JSONResponse:
    return JSONResponse(
        {"message": "An error occurred", "error": str(error)},
        status_code=500,
    )


# ---------------- routes ----------------
@lalastore_favourite_router.post("/api/lalastore-favourite/save")
def save_lalastore_favourite(request: Request, data: dict = Depends(json_body)):
    try:
        customer_id = _get_customer_id(request)
        if not customer_id:
            return _unauthorized()

        product_id = str(data.get("productId") or "").strip()
        if not product_id:
            return _bad_request("productId is required")

        if not LalaStoreProduct.find_by_id(product_id):
            return _not_found("Product not found")

        favourite, status = LalaStoreFavourite.create(product_id, customer_id)

        if status == "duplicate":
            return JSONResponse(
                {"message": "This product is already in your favourites"},
                status_code=409,
            )

        return JSONResponse(
            {"message": "Added to favourites", "favourite": favourite},
            status_code=201,
        )

    except Exception as e:
        return _server_error(e)


@lalastore_favourite_router.delete("/api/lalastore-favourite/remove")
def remove_lalastore_favourite(request: Request, productId: str | None = None):
    try:
        customer_id = _get_customer_id(request)
        if not customer_id:
            return _unauthorized()

        product_id = str(productId or "").strip()
        if not product_id:
            return _bad_request("productId is required")

        # Scoped to the caller: another customer's favourite is "not found".
        if not LalaStoreFavourite.delete_by_product(product_id, customer_id):
            return _not_found("Favourite not found")

        return JSONResponse({"message": "Removed from favourites"})

    except Exception as e:
        return _server_error(e)


@lalastore_favourite_router.get("/api/lalastore-favourite/list")
def list_lalastore_favourites(request: Request):
    try:
        customer_id = _get_customer_id(request)
        if not customer_id:
            return _unauthorized()

        favourites = LalaStoreFavourite.find_by_customer(customer_id)

        return JSONResponse({
            "totalFavourites": len(favourites),
            "favourites": favourites,
        })

    except Exception as e:
        return _server_error(e)


@lalastore_favourite_router.get("/api/lalastore-favourite/check/{product_id}")
def check_lalastore_favourite(product_id: str, request: Request):
    try:
        customer_id = _get_customer_id(request)
        if not customer_id:
            return _unauthorized()

        pid = (product_id or "").strip()
        if not pid:
            return _bad_request("productId is required")

        return JSONResponse({
            "productId": pid,
            "isFavourite": LalaStoreFavourite.is_favourite(pid, customer_id),
        })

    except Exception as e:
        return _server_error(e)
