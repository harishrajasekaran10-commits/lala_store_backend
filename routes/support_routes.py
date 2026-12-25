
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from models.lala_store_support import Support

Support_router = APIRouter()

@Support_router.post("/api/support-details/save")
async def handle_support_request(request: Request):
    try:
        data = await request.json()

        if not isinstance(data, dict) or not data:
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "message": "No valid support data provided"
                }
            )

        # Validate required fields.
        required_fields = ["name", "email", "message", "phone"]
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
                    "missing_fields": missing_fields
                }
            )

        # Create the Support model.
        support = Support(
            name=data["name"].strip(),
            email=data["email"].strip(),
            message=data["message"].strip(),
            phone=data["phone"].strip(),
            CreateAt=datetime.now(timezone.utc),
            UpdateAt=None
        )

        # Save the support request to MongoDB.
        result = support.save()

        if not result.inserted_id:
            return JSONResponse(
                status_code=500,
                content={
                    "success": False,
                    "message": "Failed to save support request"
                }
            )

        return JSONResponse(
            status_code=201,
            content={
                "success": True,
                "message": "Support request saved successfully",
                "id": str(result.inserted_id)
            }
        )

    except Exception:
        return JSONResponse(
            status_code=500,
            content={
                "success": False,
                "message": "Failed to save support request"
            }
        )
