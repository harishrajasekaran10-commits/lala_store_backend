import os
import sys
from contextlib import asynccontextmanager

from dotenv import load_dotenv

project_dir = os.path.dirname(os.path.abspath(__file__))
dotenv_path = os.path.join(project_dir, ".env")

if not os.path.isfile(dotenv_path):
    dotenv_path = os.path.join(project_dir, "env")

load_dotenv(dotenv_path=dotenv_path)

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from loguru import logger

from utils.database import mongo

from routes.lalastore_shopname_routes import lalastore_shopname_router
from routes.lala_store_product_routes import lalastore_product_router
from routes.lala_store_order_routes import lalastore_order_router
from routes.lala_store_review_routes import lalastore_review_router
from routes.lala_store_otp_routes import lalastore_otp_router
from routes.lalastore_category_routes import lalastore_category_router
from routes.lalastore_customer_auth_routes import lalastore_customer_auth_router
from routes.lala_store_social_routes import lalastore_social_router
from routes.lala_store_coming_soon_routes import lalastore_coming_soon_router
from routes.lala_store_pricing_routes import lalastore_pricing_router
from routes.lala_store_content_routes import lalastore_content_router
from routes.lala_store_unit_routes import lalastore_unit_router
from routes.lala_store_seo_routes import lalastore_seo_router
from routes.support_routes import Support_router
from routes.contactus_routes import Contactus_router
from routes.lala_store_master_routes import lalastore_master_router
from routes.lala_store_image_routes import lalastore_image_router
from routes.lala_store_r2_image_routes import lalastore_r2_image_router
from routes.lala_store_payment_routes import lalastore_payment_router
from routes.lala_store_blog_routes import router as lalastore_blog_router
from routes.lala_store_theme_routes import router as lalastore_theme_router
from routes.lala_store_report_routes import lalastore_report_router
from routes.lala_store_request_demo_routes import lalastore_request_demo_router
from routes.customer_profile_route import customer_profile_router
from routes.lala_store_coupon_route import lalastore_coupon_router
from routes.loyalty_router import loyalty_router
from routers.lalastore_favourite import lalastore_favourite_router
from routes.contact_sales_routes import contactsalesdata_router
from routes.whatsapp_automation_routes import whatsapp_automation_router
from routes.whatsapp_template_routes import whatsapp_template_router
from routes.stock_notifier_routes import stock_notifier_router
from routes.lalastore_sub_user_routes import lalastore_sub_user_router
from routes.lalastore_deal_routes import lalastore_deal_router
from routes.lala_store_loyalty_routes import lalastore_loyalty_router
from routes.whatsapp_notification_account_routes import (
    whatsapp_notification_account_router,
)


MAX_CONTENT_LENGTH = 10 * 1024 * 1024

store_mongo_uri = os.environ.get("STORE_MONGO_URI")

if not store_mongo_uri:
    raise RuntimeError(
        "MongoDB URI is not set. Define STORE_MONGO_URI in .env, env, "
        "or the process environment."
    )

mongo.init(store_mongo_uri)

logger.remove()
logger.add(sys.stdout)
logger.add(
    "lalastore.log",
    rotation="2 MB",
    retention="30 days",
    format="{time:YYYY-MM-DD HH:mm:ss} | {level} | {message}",
    backtrace=True,
    diagnose=True,
)

logger.info("MongoDB connected")


@asynccontextmanager
async def lifespan(app: FastAPI):

    # Fill monthly / yearly plan prices.
    try:
        from models.lala_store_pricing import LalaStorePlan

        touched = LalaStorePlan.backfill_prices()

        if touched:
            logger.info(
                f"Pricing: backfilled prices on {touched} plan(s)"
            )

    except Exception as e:
        logger.warning(f"Pricing backfill skipped: {e}")

    # Seed master categories and units.
    try:
        from models.lala_store_master import seed_master_data

        cats, units = seed_master_data()

        if cats or units:
            logger.info(
                f"Master data: added {cats} categories and {units} units"
            )

    except Exception as e:
        logger.warning(f"Master data seeding skipped: {e}")

    # WhatsApp Node.js service is intentionally NOT started here.
    # Run it independently using:
    # cd whatsapp-service
    # node server.js

    # Abandoned-cart WhatsApp reminders
    # (change the import path if your file is not utils/cart_reminder.py)
    try:
        from utils.lala_cart_reminder import start_cart_reminder_scheduler

        start_cart_reminder_scheduler()
        logger.info("Cart reminder scheduler started")

    except Exception as e:
        logger.warning(f"Cart reminder scheduler skipped: {e}")

    try:
        yield

    finally:
        # Close only the Python backend's MongoDB connection.
        try:
            mongo.close()
            logger.info("FastAPI MongoDB connection closed")

        except Exception as e:
            logger.exception(f"MongoDB shutdown error: {e}")


app = FastAPI(
    title="LalaStore API",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"]
)


@app.middleware("http")
async def limit_body_size(request: Request, call_next):

    length = request.headers.get("content-length")

    if length and length.isdigit() and int(length) > MAX_CONTENT_LENGTH:
        return JSONResponse(
            {"message": "Request body is too large"},
            status_code=413
        )

    return await call_next(request)


# LALA Store API routers

app.include_router(lalastore_shopname_router)
app.include_router(lalastore_product_router)
app.include_router(lalastore_order_router)
app.include_router(lalastore_review_router)
app.include_router(lalastore_otp_router)
app.include_router(lalastore_category_router)
app.include_router(lalastore_customer_auth_router)
app.include_router(lalastore_payment_router)
app.include_router(lalastore_social_router)
app.include_router(lalastore_coming_soon_router)
app.include_router(lalastore_pricing_router)
app.include_router(lalastore_content_router)
app.include_router(lalastore_unit_router)
app.include_router(lalastore_seo_router)
app.include_router(Support_router)
app.include_router(Contactus_router)
app.include_router(lalastore_master_router)
app.include_router(lalastore_image_router)
app.include_router(lalastore_r2_image_router)
app.include_router(lalastore_blog_router)
app.include_router(lalastore_theme_router)
app.include_router(lalastore_report_router)
app.include_router(lalastore_request_demo_router)
app.include_router(customer_profile_router)
app.include_router(lalastore_coupon_router)
app.include_router(lalastore_favourite_router)
app.include_router(whatsapp_automation_router)
app.include_router(loyalty_router)
app.include_router(whatsapp_template_router)
app.include_router(contactsalesdata_router)
app.include_router(lalastore_deal_router)
app.include_router(stock_notifier_router)
app.include_router(lalastore_sub_user_router)
app.include_router(lalastore_loyalty_router)
app.include_router(whatsapp_notification_account_router)


# TEMPORARY test route: uncomment to force a reminder right now, e.g.
#   /api/test-cart-reminder?mobile=9080602475
# Remove it again after testing, because anyone could call it.
#
# @app.get("/api/test-cart-reminder")
# def test_cart_reminder(mobile: str):
#     from utils.cart_reminder import run_cart_reminders
#     return {"sent": run_cart_reminders(only_mobile=mobile)}


if __name__ == "__main__":

    import uvicorn

    uvicorn.run(
        "app:app",
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5002)),
        reload=True
    )


# Production:
# uvicorn app:app --host 0.0.0.0 --port 5002 --workers 4
#
# Or:
# gunicorn -k uvicorn.workers.UvicornWorker -w 4 -b 0.0.0.0:5002 asgi:app