# routes/lalastore_order_routes.py
from typing import Optional
from fastapi import BackgroundTasks
import re
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from models.lala_store_order import (
    LalaStoreOrder, NEEDS_TRACKING, TRACKING_RE, LalaStoreOrderAdmin, normalize_tracking,
)
from models.lala_store_customer import LalaStoreCustomer
from models.lala_store_product import LalaStoreProduct
from models.lalastore_shopname import LalaStoreShopAdmin
from utils.database import mongo
from utils.request import json_body
from utils.lala_whatsapp import (
    seller_mobile_from_shop,
    buyer_mobile_from_order,
    whatsapp_send_pdf,
)
from bson import ObjectId
from models.firebase_service import send_push
from utils.customer_notification_service import (  
    notify_customer_order_placed,
    notify_customer_order_status,
    notify_customer_order_cancelled,
)
import logging
from fastapi.encoders import jsonable_encoder
from utils.whatsapp_order_automation import (
    send_order_confirmation,
    send_order_status_update,
)
from models.lala_store_whatsapp_notification_settings import (
    LalaStoreWhatsAppNotificationSettings,
)
logger = logging.getLogger(__name__)
lalastore_order_router = APIRouter()


def _restore_stock(lines):
    """Give the stock back when an order is cancelled (best effort, never fails the request)."""
    for line in lines or []:
        pid = line.get("productId")
        qty = line.get("qty", 0)
        if not pid or not qty:
            continue
        try:
            if hasattr(LalaStoreProduct, "increment_stock"):
                LalaStoreProduct.increment_stock(pid, qty)
            else:
                # NOTE: change "lala_store_product" if your products collection has another name
                mongo.db.lala_store_product.update_one(
                    {"_id": ObjectId(pid)}, {"$inc": {"stock": int(qty)}}
                )
        except Exception:
            pass


def notify_buyer(fcm_token, order_id, total):
    """Runs after the response is sent. Must never raise."""
    try:
        send_push(
            [fcm_token],
            title="Order placed ✅",
            body=f"Your order #{order_id} (₹{total}) has been received.",
            data={"type": "order_placed", "orderId": order_id},
        )
    except Exception:
        logger.exception("Order push notification failed")


def notify_seller(seller_id, order_id, buyer, total):
    """Notification for the merchant app. Must never raise."""
    try:
        shop = mongo.db.lala_store_shop.find_one(
            {"_id": ObjectId(seller_id)}, {"fcmToken": 1}
        )
        token = ((shop or {}).get("fcmToken") or "").strip()
        if not token:
            logger.warning("No device token for seller %s", seller_id)
            return

        invalid = send_push(
            [token],
            title="New order received 🛒",
            body=f"{buyer} placed an order",
            data={"type": "new_order", "orderId": order_id},
        )
        if invalid:
            # token is dead, remove it so we stop sending to it
            mongo.db.lala_store_shop.update_one(
                {"_id": ObjectId(seller_id)},
                {"$unset": {"fcmToken": ""}},
            )
    except Exception:
        logger.exception("Seller push notification failed")


def notify_whatsapp(seller_id, order_id, mobile):
    """WhatsApp (order PDF) to BUYER and SELLER. Runs after the response is sent.
    Seller number (string) comes from the SHOP, buyer number (string) from the ORDER.
    Must never raise."""
    try:
        logger.info("WhatsApp task STARTED for order %s", order_id)
        shop = mongo.db.lala_store_shop.find_one(
            {"_id": ObjectId(seller_id)}, {"mobile": 1, "systemPreference": 1}
        )
        seller_mobile = seller_mobile_from_shop(shop)      # e.g. "919566540237"
        buyer_mobile = buyer_mobile_from_order(mobile)     # e.g. "919876543210"
        logger.info("WhatsApp numbers for %s -> buyer=%r seller=%r", order_id, buyer_mobile, seller_mobile)

        recipients = []
        if buyer_mobile:
            recipients.append({"mobile": buyer_mobile, "role": "buyer"})
        if seller_mobile:
            recipients.append({"mobile": seller_mobile, "role": "seller"})

        body, code = whatsapp_send_pdf(recipients, order_id, seller_id)
        logger.info("WhatsApp result for %s: %s %s", order_id, code, body)
    except Exception:
        logger.exception("Order WhatsApp notification failed")


@lalastore_order_router.post('/api/lalastore-order/save')
def create_lalastore_order(
    background_tasks: BackgroundTasks,
    data: dict = Depends(json_body),
):
    try:
        seller_id = data.get("sellerId")
        buyer = (data.get("buyer") or "").strip()
        mobile = str(data.get("mobile") or "").strip()      # always a string
        address = (data.get("address") or "").strip()
        landmark = (data.get("landmark") or "").strip()
        lines = data.get("lines") or []
        subtotal = data.get("subtotal", 0)
        fee = data.get("fee", 0)
        payment_method = data.get("paymentMethod", "Cash on Delivery")
        client_order_id = data.get("orderId") or data.get("id")
        fcm_token = (data.get("fcmToken") or "").strip()

        if not seller_id or not buyer or not mobile or not address or not lines:
            return JSONResponse({'message': 'sellerId, buyer, mobile, address and lines are required'}, status_code=400)

        try:
            customer_id = LalaStoreCustomer.find_or_create(buyer, mobile, address, landmark)
        except ValueError:
            return JSONResponse({'message': 'Invalid mobile number'}, status_code=400)

        order = LalaStoreOrder(
            seller_id=seller_id, customer_id=customer_id, buyer=buyer,
            address=address, mobile=mobile, landmark=landmark,
            lines=lines, subtotal=subtotal, fee=fee, payment_method=payment_method,
            order_id=client_order_id,
        )
        order.save()

        for line in lines:
            pid = line.get("productId")
            qty = line.get("qty", 0)
            if pid and qty:
                try:
                    LalaStoreProduct.decrement_stock(pid, qty)
                except Exception:
                    logger.exception("Stock decrement failed for product %s", pid)

        total = (subtotal or 0) + (fee or 0)

        # 1) Push to the user (buyer) - only if their app sent a token
        if fcm_token:
            background_tasks.add_task(notify_buyer, fcm_token, order.order_id, total)

        background_tasks.add_task(notify_customer_order_placed, customer_id, order.order_id, total)    

        # 2) Push to the merchant - always, using sellerId
        background_tasks.add_task(notify_seller, seller_id, order.order_id, buyer, total)

        # WhatsApp notification: use ONLY the seller-selected provider.
        try:
            notification_settings = (
                LalaStoreWhatsAppNotificationSettings.get_settings(seller_id)
            )

            notification_provider = (
                notification_settings.get("notificationProvider") or "meta"
            ).strip().lower()

            logger.info(
                "WhatsApp provider selected: seller=%s provider=%s order=%s",
                seller_id,
                notification_provider,
                order.order_id,
            )

            if notification_provider == "meta":
                # Preserve the existing Meta buyer + seller PDF notification.
                background_tasks.add_task(
                    notify_whatsapp,
                    seller_id,
                    order.order_id,
                    mobile,
                )

            elif notification_provider == "qr":
                # Use only the seller's selected QR WhatsApp connection.
                background_tasks.add_task(
                    send_order_confirmation,
                    seller_id,
                    order.order_id,
                )

            else:
                logger.error(
                    "Unsupported WhatsApp notification provider: %s",
                    notification_provider,
                )

        except Exception:
            logger.exception(
                "Could not schedule WhatsApp notification for order %s",
                order.order_id,
            )


        return JSONResponse({
            'message': 'Order placed successfully',
            'id': order.order_id,
            'orderId': order.order_id,
            'lala_store_order_id': order.order_id,
            '_id': order.mongo_id,
            'customerId': customer_id,
            'status': order.status,
            'placedAt': order.CreateAt.isoformat(),
            'updatedAt': order.UpdateAt.isoformat(),
        }, status_code=201)
    except Exception as e:
        logger.exception("Order creation failed")
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# DEBUG: re-send the WhatsApp messages of an existing order and SEE the result.
# Open  /api/lalastore-order/whatsapp-test/<orderId>  in the browser. Remove when WhatsApp works.
@lalastore_order_router.get('/api/lalastore-order/whatsapp-test/{order_id}')
def whatsapp_test(order_id: str):
    try:
        order = LalaStoreOrder.find_by_id(order_id)
        if not order:
            return JSONResponse({'message': 'Order not found'}, status_code=404)

        shop = mongo.db.lala_store_shop.find_one(
            {"_id": ObjectId(order.get("sellerId"))}, {"mobile": 1, "systemPreference": 1}
        )
        seller_mobile = seller_mobile_from_shop(shop)
        buyer_mobile = buyer_mobile_from_order(order.get("mobile"))

        recipients = []
        if buyer_mobile:
            recipients.append({"mobile": buyer_mobile, "role": "buyer"})
        if seller_mobile:
            recipients.append({"mobile": seller_mobile, "role": "seller"})

        body, code = whatsapp_send_pdf(recipients, order["orderId"])
        return JSONResponse({
            "buyerMobile": buyer_mobile or "INVALID/EMPTY",
            "sellerMobile": seller_mobile or "INVALID/EMPTY (shop has no usable mobile)",
            "statusCode": code,
            "result": body,
        })
    except Exception as e:
        logger.exception("whatsapp-test failed")
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_order_router.get('/api/lalastore-order/list')
def list_lalastore_orders(sellerId: Optional[str] = None, customerId: Optional[str] = None):
    try:
        orders = LalaStoreOrder.find_all(seller_id=sellerId, customer_id=customerId)
        return JSONResponse(orders)
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


@lalastore_order_router.get('/api/lalastore-order/get/{order_id}')
def get_lalastore_order(order_id: str):
    try:
        order = LalaStoreOrder.find_by_id(order_id)
        if not order:
            return JSONResponse({'message': 'Order not found'}, status_code=404)
        return JSONResponse(order)
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# Anyone with a tracking ID can see the status (no address / phone is returned)
@lalastore_order_router.get('/api/lalastore-order/track/{tracking_id}')
def track_lalastore_order(tracking_id: str):
    try:
        order = LalaStoreOrder.find_by_tracking_id(tracking_id)
        if not order:
            return JSONResponse({'message': 'No order found for this tracking ID'}, status_code=404)
        return JSONResponse({
            'id': order['id'],
            'trackingId': order.get('trackingId', ''),
            'status': order.get('status'),
            'courier': order.get('courier', ''),
            'eta': order.get('eta', ''),
            'note': order.get('note', ''),
            'placedAt': order.get('placedAt'),
            'updatedAt': order.get('updatedAt'),
        })
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


# Seller tracking editor AND customer cancel ({"status": "Cancelled"}).
# Status is driven by the tracking ID:
#   * tracking ID added while Placed/Packed        -> status becomes "Shipped"
#   * Shipped / Out for delivery / Delivered       -> tracking ID is required
@lalastore_order_router.put('/api/lalastore-order/update-status/{order_id}')
def update_lalastore_order_status(order_id: str, background_tasks: BackgroundTasks, payload: dict = Depends(json_body)):
    try:
        order = LalaStoreOrder.find_by_id(order_id)
        if not order:
            return JSONResponse({'message': f'Order {order_id} not found'}, status_code=404)

        current_status = order.get("status")
        if current_status in ("Delivered", "Cancelled"):
            return JSONResponse({'message': f'Order already {current_status}'}, status_code=409)

        patch = {}
        for key in ("courier", "eta", "note"):
            if key in payload:
                patch[key] = (payload.get(key) or "").strip()

        new_status = payload.get("status", current_status)
        tracking = (
            normalize_tracking(payload.get("trackingId"))
            if "trackingId" in payload
            else order.get("trackingId", "")
        )

        # --- cancel ---
        if new_status == "Cancelled":
            if current_status not in ("Placed", "Packed"):
                return JSONResponse({'message': 'This order can no longer be cancelled'}, status_code=400)
            patch["status"] = "Cancelled"

        else:
            # --- tracking ID validation ---
            if tracking and not TRACKING_RE.match(tracking):
                return JSONResponse({
                    'message': 'Tracking ID must be 5-30 characters: letters, numbers and "-" only'
                }, status_code=400)

            # --- status from tracking ID ---
            if tracking and new_status in ("Placed", "Packed"):
                new_status = "Shipped"          # tracking added -> shipped automatically

            if new_status in NEEDS_TRACKING and not tracking:
                return JSONResponse({
                    'message': f'Add a tracking ID before marking the order as "{new_status}"'
                }, status_code=400)

            patch["trackingId"] = tracking
            patch["status"] = new_status

        try:
            ok = LalaStoreOrder.update_tracking(order_id, patch)
        except ValueError as ve:
            return JSONResponse({'message': str(ve)}, status_code=409)
        if not ok:
            return JSONResponse({'message': 'Nothing to update'}, status_code=400)

        # QR-based WhatsApp notification for genuine status changes.
        updated_status = patch.get("status") or current_status

        if updated_status != current_status:
            background_tasks.add_task(
                send_order_status_update,
                order.get("sellerId"),
                order_id,
                updated_status,
            )

        # cancelled (by customer or seller): put the stock back in the database
        if patch.get("status") == "Cancelled":
            _restore_stock(order.get("lines"))

            seller_id = order.get("sellerId")
            buyer = order.get("buyer") or "Customer"
            total = (order.get("subtotal") or 0) + (order.get("fee") or 0)

            if seller_id:
                background_tasks.add_task(
                    notify_seller_cancelled,
                    seller_id,
                    order_id,
                    buyer,
                    total,
                )

                background_tasks.add_task(
                    notify_customer_order_cancelled,
                    order.get("customerId") or "",
                    order_id,
                )

        if patch.get("status") != "Cancelled":
            background_tasks.add_task(
            notify_customer_order_status,
            order.get("customerId") or "",
            order_id,
            patch.get("status") or current_status,
        ) 

        updated = LalaStoreOrder.find_by_id(order_id)
        return JSONResponse({'message': 'Order updated successfully', 'order': updated})
    except Exception as e:
        return JSONResponse({'message': 'An error occurred', 'error': str(e)}, status_code=500)


def notify_seller_cancelled(seller_id, order_id, buyer, total):
    """Runs after the response is sent. Must never raise."""
    try:
        shop = mongo.db.lala_store_shop.find_one(
            {"_id": ObjectId(seller_id)}, {"fcmToken": 1}
        )
        token = ((shop or {}).get("fcmToken") or "").strip()
        if not token:
            logger.warning("No device token for seller %s", seller_id)
            return

        invalid = send_push(
            [token],
            title="Order cancelled ❌",
            body=f"{buyer} cancelled order #{order_id}",
            data={"type": "order_cancelled", "orderId": order_id},
        )
        if invalid:
            mongo.db.lala_store_shop.update_one(
                {"_id": ObjectId(seller_id)},
                {"$unset": {"fcmToken": ""}},
            )
    except Exception:
        logger.exception("Seller cancel notification failed")
        
@lalastore_order_router.get('/api/lalastore-admin/dashboard-summary')
def admin_dashboard_summary():
    try:
        shop = LalaStoreOrder.dashboard_counts()
        ords = LalaStoreOrder.dashboard_summary(limit=8)
        names = LalaStoreOrder.names_by_ids([o["sellerId"] for o in ords["latest"]])

        return JSONResponse(jsonable_encoder({
            **shop,
            "orders": ords["orders"],
            "orderValue": ords["orderValue"],
            "newOrders": ords["newOrders"],
            "delivered": ords["delivered"],
            "latestOrders": [
                {**o, "shop": names.get(o["sellerId"], "-")} for o in ords["latest"]
            ],
        }))
    except Exception:
        logger.exception("Dashboard summary failed")
        return JSONResponse({'message': 'Failed to load summary.'}, status_code=500)
    
    
@lalastore_order_router.post('/api/lalastore-admin/shops')
def admin_shops_page(data: dict = Depends(json_body)):
    try:
        def _int(v, default):
            try:
                return int(v)
            except (TypeError, ValueError):
                return default

        page = max(_int(data.get("page"), 1), 1)
        limit = min(max(_int(data.get("limit"), 10), 1), 100)
        search = str(data.get("search") or "").strip()
        status = str(data.get("status") or "All")
        offset = (page - 1) * limit

        shops, total = LalaStoreShopAdmin.shops_page(
            offset=offset, limit=limit, search=search, status=status
        )

        return JSONResponse(jsonable_encoder(
            {"data": shops, "total": total}, custom_encoder={ObjectId: str}
        ))
    except Exception:
        logger.exception("Admin shops page failed")
        return JSONResponse({'message': 'Failed to load shops.'}, status_code=500)
    

def _page_args(data):
    def _int(v, default):
        try:
            return int(v)
        except (TypeError, ValueError):
            return default
    page = max(_int(data.get("page"), 1), 1)
    limit = min(max(_int(data.get("limit"), 10), 1), 100)
    return (page - 1) * limit, limit


@lalastore_order_router.post('/api/lalastore-admin/orders')
def admin_orders_page(data: dict = Depends(json_body)):
    try:
        offset, limit = _page_args(data)
        rows, total = LalaStoreOrderAdmin.orders_page(
            offset=offset, limit=limit,
            search=str(data.get("search") or "").strip(),
            status=str(data.get("status") or "All"),
        )
        return JSONResponse(jsonable_encoder({"data": rows, "total": total}, custom_encoder={ObjectId: str}))
    except Exception:
        logger.exception("Admin orders page failed")
        return JSONResponse({'message': 'Failed to load orders.'}, status_code=500)


@lalastore_order_router.post('/api/lalastore-admin/customers')
def admin_customers_page(data: dict = Depends(json_body)):
    try:
        offset, limit = _page_args(data)
        rows, total = LalaStoreOrderAdmin.customers_page(
            offset=offset, limit=limit, search=str(data.get("search") or "").strip(),
        )
        return JSONResponse(jsonable_encoder({"data": rows, "total": total}, custom_encoder={ObjectId: str}))
    except Exception:
        logger.exception("Admin customers page failed")
        return JSONResponse({'message': 'Failed to load customers.'}, status_code=500)