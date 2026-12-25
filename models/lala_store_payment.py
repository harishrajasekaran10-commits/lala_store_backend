from datetime import datetime, timedelta, timezone

from bson import ObjectId

from utils.database import mongo

# Must match GST_PERCENT and DEFAULT_PLANS in the React file



def _round(x: float) -> int:
    """Same as JavaScript Math.round for positive numbers."""
    return int(x + 0.5)


def _oid(v):
    try:
        return ObjectId(v)
    except Exception:
        return None


class LalaStorePayment:
    def __init__(self, razorpay_payment_id: str, razorpay_order_id: str,
                 sellerId: str, phoneNumberPayment: str, userNamePayment: str,
                 EmailPayment: str, Actual_plan_cost: int, Amount_payed: int,
                 Discount_percentage: int = 0, PaymentPlan: str = None,
                 billing: str = None, status: str = None,
                 CreateAt: datetime = None, UpdateAt: datetime = None):
        self.razorpay_payment_id = razorpay_payment_id
        self.razorpay_order_id = razorpay_order_id
        self.sellerId = sellerId
        self.phoneNumberPayment = phoneNumberPayment
        self.userNamePayment = userNamePayment
        self.EmailPayment = EmailPayment
        self.Actual_plan_cost = Actual_plan_cost
        self.Amount_payed = Amount_payed
        self.Discount_percentage = Discount_percentage
        self.PaymentPlan = PaymentPlan
        self.billing = billing
        self.status = status
        self.CreateAt = CreateAt
        self.UpdateAt = UpdateAt
        self.creation_date = datetime.now(timezone.utc)

    def json(self):
        return {
            'razorpay_payment_id': self.razorpay_payment_id,
            'razorpay_order_id': self.razorpay_order_id,
            'sellerId': self.sellerId,
            'phoneNumberPayment': self.phoneNumberPayment,
            'userNamePayment': self.userNamePayment,
            'EmailPayment': self.EmailPayment,
            'Actual_plan_cost': self.Actual_plan_cost,
            'Amount_payed': self.Amount_payed,
            'Discount_percentage': self.Discount_percentage,
            'PaymentPlan': self.PaymentPlan,
            'billing': self.billing,
            'status': self.status,
            'CreateAt': self.CreateAt,
            'UpdateAt': self.UpdateAt,
            'creation_date': self.creation_date,
        }

    @classmethod
    def from_json(cls, json_data):
        return cls(
            json_data['razorpay_payment_id'], json_data['razorpay_order_id'],
            json_data['sellerId'], json_data['phoneNumberPayment'],
            json_data['userNamePayment'], json_data['EmailPayment'],
            json_data['Actual_plan_cost'], json_data['Amount_payed'],
            json_data['Discount_percentage'], json_data['PaymentPlan'],
            json_data['billing'], json_data['status'],
            json_data['CreateAt'], json_data['UpdateAt'],
        )

    def save(self):
        return mongo.db.lala_store_paymentdetails.insert_one(self.json())

    # ---------------- helpers used by the routes ----------------



    @staticmethod
    def shop_exists(shop_id: str) -> bool:
        oid = _oid(shop_id)
        return bool(oid and mongo.db.lala_store_shop.find_one({"_id": oid}, {"_id": 1}))

    @staticmethod
    def get_by_payment_id(payment_id: str):
        return mongo.db.lala_store_paymentdetails.find_one({"razorpay_payment_id": payment_id})

    @staticmethod
    def activate_shop_plan(seller_id: str, plan_name: str, billing: str, start_date, end_date):
        mongo.db.lala_store_shop.update_one(
            {"_id": _oid(seller_id)},
            {"$set": {
                "paymentPlan": plan_name,
                # "billingCycle": billing,
                "subscriptionStartDate": start_date,
                "subscriptionEndDate": end_date,
                "UpdateAt": datetime.now(timezone.utc)
            }},
        )


    @staticmethod
    def get_all_pricing_plans():
        """All active plan documents, in display order, with every field from the collection."""
        rows = mongo.db.lala_store_pricingplans.find(
            {"active": {"$ne": False}}
        ).sort("order", 1)

        plans = []
        for r in rows:
            r["_id"] = str(r["_id"])        # ObjectId is not JSON serializable
            r["id"] = r.get("planId")       # extra key, in case your merge matches on id
            plans.append(r) # For debugging; remove in production
        return plans     

    @staticmethod
    def get_shop_subscription(shop_id: str):
        oid = _oid(shop_id)
        if not oid:
            return None

        return mongo.db.lala_store_shop.find_one(
            {"_id": oid},
            {
                "_id": 0,
                "paymentPlan": 1,
                "subscriptionStartDate": 1,
                "subscriptionEndDate": 1,
            },
        )