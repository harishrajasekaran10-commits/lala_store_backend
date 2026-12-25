# M:\Lala Info Project\Lala store\lala-store-backend\routes\whatsapp_template_routes.py
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from models.lala_store_whatsapp_templates import (
    LalaStoreWhatsAppTemplates,
)
from models.lala_store_seller_auth import LalaStoreSellerSession


whatsapp_template_router = APIRouter(
    prefix="/api/whatsapp-templates",
    tags=["WhatsApp Templates"],
)


def get_authenticated_seller(request: Request):
    authorization = request.headers.get("Authorization", "")

    token = (
        authorization[7:].strip()
        if authorization.startswith("Bearer ")
        else ""
    )

    if not token:
        return None

    session = LalaStoreSellerSession.find(token)

    if not session:
        return None

    return session.get("sellerId")


@whatsapp_template_router.get("")
async def get_whatsapp_templates(request: Request):

    seller_id = get_authenticated_seller(request)

    if not seller_id:
        return JSONResponse(
            status_code=401,
            content={
                "success": False,
                "message": "Unauthorized seller",
            },
        )

    try:
        templates = LalaStoreWhatsAppTemplates.get_templates(
            seller_id
        )

        return {
            "success": True,
            "message": "WhatsApp templates fetched successfully",
            "data": templates,
        }

    except Exception:
        return JSONResponse(
            status_code=500,
            content={
                "success": False,
                "message": "Failed to fetch WhatsApp templates",
            },
        )


@whatsapp_template_router.put("")
async def update_whatsapp_templates(request: Request):

    seller_id = get_authenticated_seller(request)

    if not seller_id:
        return JSONResponse(
            status_code=401,
            content={
                "success": False,
                "message": "Unauthorized seller",
            },
        )

    try:
        payload = await request.json()

        templates = LalaStoreWhatsAppTemplates.update_templates(
            seller_id,
            payload,
        )

        return {
            "success": True,
            "message": "WhatsApp templates updated successfully",
            "data": templates,
        }

    except ValueError as error:
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "message": str(error),
            },
        )

    except Exception:
        return JSONResponse(
            status_code=500,
            content={
                "success": False,
                "message": "Failed to update WhatsApp templates",
            },
        )
