# routes/lala_store_report_routes.py
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from utils.request import json_body
from utils.report_limits import (
    check_and_reserve_report_slot,
    rollback_report_reservation,
    PLAN_LIMITS,
    LimitReachedError,
)
from utils.database import mongo
from models.lala_store_product import LalaStoreProduct
from datetime import datetime
from models.lala_store_payment import LalaStorePayment
from fastapi.responses import Response
from utils.report_generator import build_csv, build_pdf

lalastore_report_router = APIRouter()


def _empty_usage(plan: str, message: str) -> dict:
    """Consistent shape for 'no plan / no subscription' so the UI never breaks."""
    return {
        "plan": plan or "starter",
        "reportsGenerated": 0,
        "monthlyLimit": 0,
        "remaining": 0,
        "canGenerate": False,
        "periodStart": None,
        "periodEnd": None,
        "message": message,
    }


@lalastore_report_router.get("/api/lalastore-report/usage")
def get_report_usage(sellerId: str):
    if not sellerId:
        return JSONResponse({"message": "sellerId is required"}, status_code=400)

    try:
        # 1. Fetch the exact same way the payment route does
        subscription = LalaStorePayment.get_shop_subscription(sellerId)
        if not subscription:
            return JSONResponse(
                _empty_usage("starter", "No active subscription found"),
                status_code=200,
            )

        # 2. Extract the plan. Note: It uses 'paymentPlan' based on the payment route response
        plan_str = str(
            subscription.get("paymentPlan") or 
            subscription.get("plan") or 
            "starter"
        ).lower()
        
        if "pro" in plan_str:
            plan = "pro"
        elif "growth" in plan_str:
            plan = "growth"
        else:
            plan = "starter"

        limit = PLAN_LIMITS.get(plan, 0)

        if limit == 0:
            return JSONResponse(
                _empty_usage(plan, f"Feature requires Growth or Pro plan. (Found: {plan_str})"),
                status_code=200,
            )

        # 3. Get dates from the subscription doc
        period_start = subscription.get("subscriptionStartDate")
        period_end = subscription.get("subscriptionEndDate")

        usage = mongo.db.lala_store_report_usage.find_one(
            {"sellerId": sellerId, "periodStart": period_start}
        )
        generated = int(usage.get("reportsGenerated", 0)) if usage else 0

        return JSONResponse(
            {
                "plan": plan,
                "reportsGenerated": generated,
                "monthlyLimit": limit,
                "remaining": max(0, limit - generated),
                "periodStart": str(period_start) if period_start else None,
                "periodEnd": str(period_end) if period_end else None,
                "canGenerate": generated < limit,
            },
            status_code=200,
        )
    except Exception as e:
        print(f"Error in report usage: {e}")
        return JSONResponse({"message": "An error occurred", "error": str(e)}, status_code=500)


@lalastore_report_router.post("/api/lalastore-report/generate")
def generate_individual_report(data: dict = Depends(json_body)):
    seller_id = data.get("sellerId")
    if not seller_id:
        return JSONResponse({"message": "sellerId is required"}, status_code=400)

    try:
        # 🚨 Fetch the exact same way the usage route does 🚨
        subscription = LalaStorePayment.get_shop_subscription(seller_id)
        
        if not subscription:
            return JSONResponse({"message": "Active subscription required"}, status_code=403)
        
        # Pass the subscription doc directly to the limit checker
        usage = check_and_reserve_report_slot(mongo.db, seller_id, subscription)
        
        try:
            products = LalaStoreProduct.find_all(seller_id)
            report_data = {
                "generatedAt": datetime.utcnow().isoformat(),
                "totalProducts": len(products),
                "products": products,
            }
            return JSONResponse(
                {
                    "success": True,
                    "report": report_data,
                    "usage": {
                        "reportsGenerated": usage["reportsGenerated"],
                        "monthlyLimit": usage["monthlyLimit"],
                        "remaining": usage["monthlyLimit"]
                        - usage["reportsGenerated"],
                    },
                },
                status_code=200,
            )
        except Exception as e:
            # Rollback using the correct date field
            rollback_report_reservation(
                mongo.db, seller_id, subscription.get("subscriptionStartDate")
            )
            return JSONResponse(
                {"message": "Report generation failed", "error": str(e)},
                status_code=500,
            )

    except LimitReachedError as le:
        return JSONResponse(
            {"message": str(le), "code": "LIMIT_REACHED"}, status_code=429
        )
    except ValueError as ve:
        return JSONResponse(
            {"message": str(ve), "code": "PLAN_RESTRICTED"}, status_code=403
        )
    except Exception as e:
        return JSONResponse(
            {"message": "An error occurred", "error": str(e)},
            status_code=500,
        )
    
@lalastore_report_router.get("/api/lalastore-report/download")
def download_report(sellerId: str, format: str = "pdf"):
    """
    Download a product report as PDF or CSV.
    Counts against the seller's monthly report quota.

    Query params:
      - sellerId  (required)
      - format    "pdf" (default) or "csv"
    """
    if not sellerId:
        return JSONResponse({"message": "sellerId is required"}, status_code=400)

    fmt = (format or "pdf").lower()
    if fmt not in ("pdf", "csv"):
        return JSONResponse(
            {"message": "format must be 'pdf' or 'csv'"}, status_code=400
        )

    try:
        subscription = LalaStorePayment.get_shop_subscription(sellerId)
        if not subscription:
            return JSONResponse(
                {"message": "Active subscription required", "code": "NO_SUBSCRIPTION"},
                status_code=403,
            )

        # Reserve a slot — same quota logic as /generate
        usage = check_and_reserve_report_slot(mongo.db, sellerId, subscription)

        try:
            products = LalaStoreProduct.find_all(sellerId)
            shop_name = subscription.get("shopName") or sellerId

            stamp = datetime.utcnow().strftime("%Y%m%d-%H%M%S")

            if fmt == "csv":
                data = build_csv(products, sellerId)
                media_type = "text/csv; charset=utf-8"
                filename = f"product-report-{stamp}.csv"
            else:
                data = build_pdf(products, sellerId, shop_name)
                media_type = "application/pdf"
                filename = f"product-report-{stamp}.pdf"

            headers = {
                "Content-Disposition": f'attachment; filename="{filename}"',
                "X-Report-Usage": str(usage["reportsGenerated"]),
                "X-Report-Limit": str(usage["monthlyLimit"]),
            }
            return Response(content=data, media_type=media_type, headers=headers)

        except Exception as e:
            rollback_report_reservation(
                mongo.db, sellerId, subscription.get("subscriptionStartDate")
            )
            return JSONResponse(
                {"message": "Report generation failed", "error": str(e)},
                status_code=500,
            )

    except LimitReachedError as le:
        return JSONResponse(
            {"message": str(le), "code": "LIMIT_REACHED"}, status_code=429
        )
    except ValueError as ve:
        return JSONResponse(
            {"message": str(ve), "code": "PLAN_RESTRICTED"}, status_code=403
        )
    except Exception as e:
        return JSONResponse(
            {"message": "An error occurred", "error": str(e)}, status_code=500
        )