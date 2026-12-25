# utils/report_limits.py
class LimitReachedError(Exception):
    pass

from datetime import datetime
from pymongo import ReturnDocument

PLAN_LIMITS = {
    "starter": 0,
    "growth": 100,
    "pro": 500,
}

class LimitReachedError(Exception):
    pass

def check_and_reserve_report_slot(db, seller_id: str, subscription: dict):
    plan_str = str(subscription.get("paymentPlan") or subscription.get("plan") or "").lower()
    if "pro" in plan_str: plan = "pro"
    elif "growth" in plan_str: plan = "growth"
    else: plan = "starter"
    
    limit = PLAN_LIMITS.get(plan, 0)

    if limit == 0:
        raise ValueError("Product Individual Reports require a Growth or Pro plan.")

    period_start = subscription.get("subscriptionStartDate")
    period_end = subscription.get("subscriptionEndDate")

    if not period_start or not period_end:
        raise ValueError("Subscription billing period is missing.")

    # 3. Atomic update
    result = db.lala_store_report_usage.find_one_and_update(
        {
            "sellerId": seller_id,
            "periodStart": period_start,
            "reportsGenerated": {"$lt": limit},
        },
        {
            "$inc": {"reportsGenerated": 1},
            "$set": {"updatedAt": datetime.utcnow()},
        },
        return_document=ReturnDocument.AFTER,
    )

    if result is not None:
        return result

    existing = db.lala_store_report_usage.find_one({
        "sellerId": seller_id,
        "periodStart": period_start,
    })

    if existing and existing.get("reportsGenerated", 0) >= limit:
        raise LimitReachedError(
            f"Report limit reached ({limit}/{limit}). Please upgrade your plan."
        )

    try:
        db.lala_store_report_usage.insert_one({
            "sellerId": seller_id,
            "periodStart": period_start,
            "periodEnd": period_end,
            "monthlyLimit": limit,
            "plan": plan,
            "reportsGenerated": 1,
            "createdAt": datetime.utcnow(),
            "updatedAt": datetime.utcnow(),
        })
    except Exception:
        # Handle race condition
        retried = db.lala_store_report_usage.find_one_and_update(
            {
                "sellerId": seller_id,
                "periodStart": period_start,
                "reportsGenerated": {"$lt": limit},
            },
            {
                "$inc": {"reportsGenerated": 1},
                "$set": {"updatedAt": datetime.utcnow()},
            },
            return_document=ReturnDocument.AFTER,
        )
        if retried is None:
            raise LimitReachedError(
                f"Report limit reached ({limit}/{limit}). Please upgrade your plan."
            )
        return retried

    return db.lala_store_report_usage.find_one({
        "sellerId": seller_id,
        "periodStart": period_start,
    })

def rollback_report_reservation(db, seller_id: str, period_start: datetime):
    db.lala_store_report_usage.update_one(
        {"sellerId": seller_id, "periodStart": period_start},
        {"$inc": {"reportsGenerated": -1}}
    )