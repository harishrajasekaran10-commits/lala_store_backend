from typing import Optional

from fastapi import APIRouter, Path
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from models.stock_notifier import StockNotifier

stock_notifier_router = APIRouter()


class SubscribeRequest(BaseModel):
    product_id: str
    customer_id: str


class UnsubscribeRequest(BaseModel):
    product_id: str
    customer_id: str
    subscription_id: Optional[str] = None


class SeenRequest(BaseModel):
    customer_id: str


# ======================================================================
# YOUR ORIGINAL ROUTES (unchanged, except status now also returns "subscribed")
# ======================================================================

@stock_notifier_router.post("/api/stock-notifier/subscribe")
def subscribe_stock_notifier(data: SubscribeRequest):
    result = StockNotifier.subscribe(data.product_id, data.customer_id)
    return JSONResponse(result, status_code=200 if result["success"] else 400)


@stock_notifier_router.delete("/api/stock-notifier/unsubscribe/{product_id}/{customer_id}")
def unsubscribe_stock_notifier(
    product_id: str = Path(...),
    customer_id: str = Path(...),
):
    result = StockNotifier.unsubscribe(product_id, customer_id)
    return JSONResponse(result, status_code=200 if result["success"] else 404)


@stock_notifier_router.get("/api/stock-notifier/status/{product_id}/{customer_id}")
def get_subscription_status(
    product_id: str = Path(...),
    customer_id: str = Path(...),
):
    subscribed = StockNotifier.is_subscribed(product_id, customer_id)
    return JSONResponse(
        {"is_subscribed": subscribed, "subscribed": subscribed},
        status_code=200,
    )


@stock_notifier_router.get("/api/stock-notifier/customer/{customer_id}")
def list_customer_subscriptions(customer_id: str = Path(...)):
    result = StockNotifier.get_customer_subscriptions(customer_id)
    return JSONResponse(result, status_code=200 if result["success"] else 400)


# ======================================================================
# NEW: mark restock alerts as seen (clears the badge in the dashboard)
# ======================================================================

@stock_notifier_router.post("/api/stock-notifier/seen")
def mark_alerts_seen(data: SeenRequest):
    result = StockNotifier.mark_seen(data.customer_id)
    return JSONResponse(result, status_code=200 if result["success"] else 400)


# ======================================================================
# NEW: the URLs the frontend (ProductDetail.tsx / Userdasboard.tsx) calls.
# They reuse the same StockNotifier methods, so nothing changes in the frontend.
# ======================================================================

@stock_notifier_router.post("/api/lalastore-stock-notify/subscribe")
def fe_subscribe(data: SubscribeRequest):
    return subscribe_stock_notifier(data)


@stock_notifier_router.post("/api/lalastore-stock-notify/unsubscribe")
def fe_unsubscribe(data: UnsubscribeRequest):
    # removes ONE subscription (by its own id) whether pending or already restocked
    result = StockNotifier.unsubscribe(data.product_id, data.customer_id, data.subscription_id)
    return JSONResponse(result, status_code=200 if result["success"] else 404)


@stock_notifier_router.get("/api/lalastore-stock-notify/status")
def fe_status(product_id: str, customer_id: str):
    return get_subscription_status(product_id, customer_id)


@stock_notifier_router.get("/api/lalastore-stock-notify/my")
def fe_my(customer_id: str):
    return list_customer_subscriptions(customer_id)


@stock_notifier_router.post("/api/lalastore-stock-notify/seen")
def fe_seen(data: SeenRequest):
    return mark_alerts_seen(data)


# main.py:
#   from routers.stock_notifier import stock_notifier_router
#   app.include_router(stock_notifier_router)