import os

import razorpay
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from loguru import logger
from pydantic import BaseModel
from datetime import datetime, timezone
from dateutil.relativedelta import relativedelta

from models.lala_store_payment import LalaStorePayment

lalastore_payment_router = APIRouter()

RAZORPAY_KEY_ID = os.environ.get("RAZORPAY_KEY_ID")
RAZORPAY_KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET")
client = razorpay.Client(auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET))


class CreateOrderBody(BaseModel):
    shopId: str
    planId: str
    billing: str
    totalAmount: float  # ✅ Receive totalAmount from frontend
    name: str
    email: str = ""
    mobile: str


class VerifyBody(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str
    shopId: str
    paymentPlan: str        # ✅ Passed from frontend
    baseAmount: float    # ✅ Passed from frontend
    totalAmount: float   # ✅ Passed from frontend
    billing: str         # ✅ Passed from frontend ("monthly" or "yearly")


@lalastore_payment_router.post("/api/lalastore-payment/create-order")
def create_order(body: CreateOrderBody):
    try:
        if not LalaStorePayment.shop_exists(body.shopId):
            return JSONResponse({"message": "Shop not found."}, status_code=404)

        amount_in_paise = int(round(body.totalAmount * 100))

        order_params = {
            "amount": amount_in_paise,  # paise, calculated on the server
            "currency": "INR",
            "payment_capture": 1,  # Auto-capture payments
            "notes": {
                "shopId": body.shopId,
                "plan_id": body.planId,
                "plan_name": body.planId,
                "billing": body.billing,
                "customer_name": body.name,
                "billing_email": body.email,
                "mobile": body.mobile,
            },
        }
        razorpay_order = client.order.create(data=order_params)

        # Same keys the React code reads
        return {
            "orderId": razorpay_order["id"],
            "amount": razorpay_order["amount"],
            "currency": razorpay_order["currency"],
            "keyId": RAZORPAY_KEY_ID,
        }

    except Exception as e:
        logger.error(f"Error creating order: {e}")
        return JSONResponse({"message": "Could not create the payment order."}, status_code=500)


@lalastore_payment_router.post("/api/lalastore-payment/verify")
def verify_payment(body: VerifyBody):
    try:
        if LalaStorePayment.get_by_payment_id(body.razorpay_payment_id):
            return {"verified": True}

        # 2. Check the Razorpay signature
        try:
            client.utility.verify_payment_signature({
                "razorpay_order_id": body.razorpay_order_id,
                "razorpay_payment_id": body.razorpay_payment_id,
                "razorpay_signature": body.razorpay_signature,
            })
        except razorpay.errors.SignatureVerificationError:
            return JSONResponse(
                {"verified": False, "message": "Payment signature mismatch."}, status_code=400
            )

        # 3. Read the order from Razorpay
        order = client.order.fetch(body.razorpay_order_id)
        notes = order.get("notes", {})

        if notes.get("shopId") != body.shopId:
            return JSONResponse({"verified": False, "message": "Order does not match this shop."}, status_code=400)

        # 4. Calculate Subscription Dates based on Billing
        now = datetime.now(timezone.utc)
        if body.billing == "yearly":
            sub_end_date = now + relativedelta(years=1)
        else:
            sub_end_date = now + relativedelta(months=1)

        # 5. Save the payment record
        payment_record = {
            "razorpay_order_id": body.razorpay_order_id,
            "razorpay_payment_id": body.razorpay_payment_id,
            "sellerId": body.shopId,
            "phoneNumberPayment": notes.get("mobile", ""),
            "userNamePayment": notes.get("customer_name", ""),
            "EmailPayment": notes.get("billing_email", ""),
            "PaymentPlan": body.paymentPlan,
            "billing": body.billing,
            "Actual_plan_cost": body.baseAmount,
            "Amount_payed": body.totalAmount,
            "Discount_percentage": 0,
            "status": "success",
            "CreateAt": now,
            "UpdateAt": None,
        }
        LalaStorePayment.from_json(payment_record).save()

        # 6. Update the plan and subscription dates on lala_store_shop
        LalaStorePayment.activate_shop_plan(
            seller_id=body.shopId, 
            plan_name=body.paymentPlan, 
            billing=body.billing,
            start_date=now,
            end_date=sub_end_date
        )

        return {"verified": True}

    except Exception as e:
        logger.error(f"Error verifying payment: {e}")
        return JSONResponse({"verified": False, "message": "Payment verification failed."}, status_code=500)



@lalastore_payment_router.get("/api/lalastore-plans")
def get_all_pricing():
    # A plain array, because the frontend checks Array.isArray(data)
    return LalaStorePayment.get_all_pricing_plans()    

class SubscriptionQueryBody(BaseModel):
    shopId: str

@lalastore_payment_router.get("/api/lalastore-payment/subscription/{shopId}")
def get_shop_subscription(shopId: str):
    try:
        if not LalaStorePayment.shop_exists(shopId):
            return JSONResponse(
                {"message": "Shop not found."},
                status_code=404,
            )

        subscription = LalaStorePayment.get_shop_subscription(shopId)

        if not subscription:
            return {
                "shopId": shopId,
                "hasSubscription": False,
                "paymentPlan": None,
                "subscriptionStartDate": None,
                "subscriptionEndDate": None,
            }

        return {
            "shopId": shopId,
            "hasSubscription": bool(subscription.get("paymentPlan")),
            "paymentPlan": subscription.get("paymentPlan"),
            "subscriptionStartDate": subscription.get("subscriptionStartDate"),
            "subscriptionEndDate": subscription.get("subscriptionEndDate"),
        }

    except Exception as e:
        logger.exception("Error fetching shop subscription: %s", e)
        return JSONResponse(
            {"message": "Failed to fetch shop subscription."},
            status_code=500,
        )

    except Exception as e:
        logger.error(f"Error fetching subscription for shop {shopId}: {e}")
        return JSONResponse(
            {"message": "Could not fetch subscription details."},
            status_code=500,
        )