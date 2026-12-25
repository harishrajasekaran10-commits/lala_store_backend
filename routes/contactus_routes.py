
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request, logger
from fastapi.responses import JSONResponse

from models.lala_store_contactus import Contactus
from routers.lalastore_captcha import generate_captcha

Contactus_router = APIRouter()

@Contactus_router.post("/api/contactus-details/save")
async def handle_support_request(request: Request):
    try:
        data = await request.json()
        
        if not isinstance(data, dict) or not data:
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "message": "No valid contact data provided"
                }
            )

        # Validate required fields.
        required_fields = ["fullName", "email", "phone", "shopName", "message"]
        missing_fields = [
            field for field in required_fields
            if not isinstance(data.get(field), str) or not data[field].strip()
        ]

        if missing_fields:
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "message": "Please provide all required fields",
                    "missing_fields": missing_fields,
                }
            )

        # Create the Support model.
        contactus = Contactus(
            fullName=data["fullName"].strip(),
            email=data["email"].strip(),
            phone=data["phone"].strip(),
            shopName=data["shopName"].strip(),
            message=data["message"].strip(),
            CreateAt=datetime.now(timezone.utc),
            UpdateAt=None,
        )

        # Save the support request to MongoDB.
        result = contactus.save()
        
        if not result.inserted_id:
            return JSONResponse(
                status_code=500,
                content={
                    "success": False,
                    "message": "Failed to save contact request"
                }
            )

        return JSONResponse(
            status_code=201,
            content={
                "success": True,
                "message": "Contact request saved successfully",
                "id": str(result.inserted_id)
            }
        )

    except Exception:
        return JSONResponse(
            status_code=500,
            content={
                "success": False,
                "message": "Failed to save contact request"
            }
        )


@Contactus_router.get("/api/store-captcha-code")
def get_captcha_code():
    """Returns a new number captcha image and its id"""
    try:
        response = generate_captcha()
        print(response)

        return JSONResponse(
            content=response,
            headers={"Cache-Control": "no-store"}
        )

    except Exception as e:
        logger.error(f"Error generating captcha: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail="Could not generate captcha"
        )
        
        