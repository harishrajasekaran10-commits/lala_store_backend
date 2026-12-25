# M:\Lala Info Project\Lala store\lala-store-backend\routes\whatsapp_automation_routes.py
from fastapi import APIRouter, Request, Depends
from fastapi.responses import JSONResponse

from utils.request import json_body
from models.lala_store_seller_auth import LalaStoreSellerSession
from models.lala_store_whatsapp_automation import (
    LalaStoreWhatsAppAutomation,
)

whatsapp_automation_router = APIRouter()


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


@whatsapp_automation_router.get(
    "/api/whatsapp-automation/settings"
)
def get_whatsapp_automation_settings(request: Request):

    session = get_authenticated_seller(request)

    if not session:
        return JSONResponse(
            {"message": "Invalid or expired seller session"},
            status_code=401,
        )

    try:
        settings = (
            LalaStoreWhatsAppAutomation.get_settings(
                session["sellerId"]
            )
        )

        return JSONResponse({
            "success": True,
            "settings": settings,
        })

    except Exception:
        return JSONResponse(
            {"message": "Failed to load automation settings"},
            status_code=500,
        )


@whatsapp_automation_router.put(
    "/api/whatsapp-automation/settings"
)
def update_whatsapp_automation_settings(
    request: Request,
    payload: dict = Depends(json_body),
):

    session = get_authenticated_seller(request)

    if not session:
        return JSONResponse(
            {"message": "Invalid or expired seller session"},
            status_code=401,
        )

    try:
        settings = (
            LalaStoreWhatsAppAutomation.update_settings(
                session["sellerId"],
                payload,
            )
        )

        return JSONResponse({
            "success": True,
            "message": "WhatsApp automation settings updated",
            "settings": settings,
        })

    except ValueError as error:
        return JSONResponse(
            {"message": str(error)},
            status_code=400,
        )

    except Exception:
        return JSONResponse(
            {"message": "Failed to update automation settings"},
            status_code=500,
        )
