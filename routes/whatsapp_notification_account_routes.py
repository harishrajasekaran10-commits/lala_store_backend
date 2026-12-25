
from fastapi import APIRouter, Request, Depends
from fastapi.responses import JSONResponse

from utils.request import json_body

from models.lala_store_seller_auth import (
    LalaStoreSellerSession,
)

from models.lala_store_whatsapp_notification_settings import (
    LalaStoreWhatsAppNotificationSettings,
)


whatsapp_notification_account_router = APIRouter()


# ============================================================
# SELLER AUTHENTICATION
# ============================================================

def get_authenticated_seller(request: Request):

    authorization = request.headers.get(
        "Authorization", ""
    )

    if not authorization.startswith("Bearer "):
        return None

    token = authorization[7:].strip()

    if not token:
        return None

    return LalaStoreSellerSession.find(token)


# ============================================================
# GET NOTIFICATION SETTINGS
# ============================================================

@whatsapp_notification_account_router.get(
    "/api/whatsapp-notification-account"
)
def get_notification_account(request: Request):

    session = get_authenticated_seller(request)

    if not session:
        return JSONResponse(
            {
                "success": False,
                "message": "Invalid or expired seller session",
            },
            status_code=401,
        )

    try:

        settings = (
            LalaStoreWhatsAppNotificationSettings.get_settings(
                session["sellerId"]
            )
        )

        return JSONResponse({
            "success": True,
            "data": settings,
        })

    except Exception:

        return JSONResponse(
            {
                "success": False,
                "message": "Failed to load notification settings",
            },
            status_code=500,
        )


# ============================================================
# UPDATE NOTIFICATION SETTINGS
# ============================================================

@whatsapp_notification_account_router.put(
    "/api/whatsapp-notification-account"
)
def save_notification_account(
    request: Request,
    payload: dict = Depends(json_body),
):

    session = get_authenticated_seller(request)

    if not session:
        return JSONResponse(
            {
                "success": False,
                "message": "Invalid or expired seller session",
            },
            status_code=401,
        )

    try:

        settings = (
            LalaStoreWhatsAppNotificationSettings.update_settings(
                session["sellerId"],
                payload,
            )
        )

        return JSONResponse({
            "success": True,
            "message": "WhatsApp notification settings saved successfully",
            "data": settings,
        })

    except ValueError as error:

        return JSONResponse(
            {
                "success": False,
                "message": str(error),
            },
            status_code=400,
        )

    except Exception:

        return JSONResponse(
            {
                "success": False,
                "message": "Failed to save notification settings",
            },
            status_code=500,
        )


# ============================================================
# CLEAR NOTIFICATION ACCOUNT
# ============================================================

@whatsapp_notification_account_router.delete(
    "/api/whatsapp-notification-account"
)
def clear_notification_account(request: Request):

    session = get_authenticated_seller(request)

    if not session:
        return JSONResponse(
            {
                "success": False,
                "message": "Invalid or expired seller session",
            },
            status_code=401,
        )

    try:

        settings = (
            LalaStoreWhatsAppNotificationSettings.clear_settings(
                session["sellerId"]
            )
        )

        return JSONResponse({
            "success": True,
            "message": "Notification account cleared successfully",
            "data": settings,
        })

    except Exception:

        return JSONResponse(
            {
                "success": False,
                "message": "Failed to clear notification settings",
            },
            status_code=500,
        )
