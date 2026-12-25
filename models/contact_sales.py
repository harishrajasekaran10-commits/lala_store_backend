from utils.database import mongo
import pymongo
from datetime import datetime, timedelta, timezone

class ContactSales:
    def __init__(
        self,
        firstName: str,
        lastName: str,
        email: str,
        phone: str,
        query: str,
        deviceInfo: str,
        CreateAt: datetime = None,
        UpdateAt: str = None,
    ):
        self.firstName = firstName
        self.lastName = lastName
        self.email = email
        self.phone = phone
        self.query = query
        self.deviceInfo = deviceInfo
        self.CreateAt = CreateAt
        self.UpdateAt = UpdateAt
        self.creation_date = datetime.now()
        

    def json(self):
        return {
            "firstName": self.firstName,
            "lastName": self.lastName,
            "email": self.email,
            "phone": self.phone,
            "query": self.query,
            "deviceInfo": self.deviceInfo,
            "CreateAt": self.CreateAt,
            "UpdateAt": self.UpdateAt,
            "creation_date": self.creation_date,
            
        }

    @classmethod
    def from_json(cls, json_data):
        return cls(
            json_data["firstName"],
            json_data["lastName"],
            json_data["email"],
            json_data["phone"],
            json_data["query"],
            json_data["deviceInfo"],
            json_data["CreateAt"],
            json_data["UpdateAt"],
        )

    @classmethod
    def from_json(cls, json_data):
        return cls(**json_data)

    def save(self):
        return mongo.db.salesContact.insert_one(self.json())

    @staticmethod
    def get_allAdmin(offset: int, limit: int, datefilter: str = ""):
        query = {}

        # Current IST time
        IST = timezone(timedelta(hours=5, minutes=30))
        now_ist = datetime.now(IST)
        # -------------------------
        # TODAY
        # -------------------------
        if datefilter == "today":
            start_ist = now_ist.replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            end_ist = start_ist + timedelta(days=1)

            # Convert IST to UTC for MongoDB
            start_utc = start_ist.astimezone(timezone.utc)
            end_utc = end_ist.astimezone(timezone.utc)

            query["CreateAt"] = {
                "$gte": start_utc,
                "$lt": end_utc
            }

        # -------------------------
        # YESTERDAY
        # -------------------------
        elif datefilter == "yesterday":
            end_ist = now_ist.replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            start_ist = end_ist - timedelta(days=1)

            start_utc = start_ist.astimezone(timezone.utc)
            end_utc = end_ist.astimezone(timezone.utc)

            query["CreateAt"] = {
                "$gte": start_utc,
                "$lt": end_utc
            }

        # -------------------------
        # THIS WEEK
        # Monday -> Sunday
        # -------------------------
        elif datefilter == "thisWeek":
            start_ist = (
                now_ist - timedelta(days=now_ist.weekday())
            ).replace(
                hour=0, minute=0, second=0, microsecond=0
            )

            end_ist = start_ist + timedelta(days=7)

            start_utc = start_ist.astimezone(timezone.utc)
            end_utc = end_ist.astimezone(timezone.utc)

            query["CreateAt"] = {
                "$gte": start_utc,
                "$lt": end_utc
            }

        # -------------------------
        # THIS MONTH
        # -------------------------
        elif datefilter == "thisMonth":
            start_ist = now_ist.replace(
                day=1,
                hour=0,
                minute=0,
                second=0,
                microsecond=0
            )

            if start_ist.month == 12:
                end_ist = start_ist.replace(
                    year=start_ist.year + 1,
                    month=1
                )
            else:
                end_ist = start_ist.replace(
                    month=start_ist.month + 1
                )

            start_utc = start_ist.astimezone(timezone.utc)
            end_utc = end_ist.astimezone(timezone.utc)

            query["CreateAt"] = {
                "$gte": start_utc,
                "$lt": end_utc
            }
        total_count = mongo.db.salesContact.count_documents(query)
        clients = list(
            mongo.db.salesContact.find(
                query,
                sort=[("CreateAt", pymongo.DESCENDING)]
            )
            .skip(offset)
            .limit(limit)
        )

        return clients, total_count

    @staticmethod
    def find_one(id):
        return mongo.db.salesContact.find_one({'_id': id})
    
    @staticmethod
    def delete(id):
        return mongo.db.salesContact.delete_one({'_id': id})
    # @staticmethod
    # def delete(id):
    #     return mongo.db.salesContact.update_one(
    #     {"_id": id},
    #     {
    #         "$set": {
    #             "deleteStatus": True,
    #             "UpdateAt": datetime.now(timezone.utc)
    #         }
    #     }
    # )

    # Added for the Admin Panel (status / admin notes / UpdateAt)
    @staticmethod
    def update(id, fields: dict):
        return mongo.db.salesContact.update_one({'_id': id}, {'$set': fields})
    
    @staticmethod
    def deleteInvoiceContacts(id):
        return mongo.db.salesContact.delete_one({'invoice_id': id})
    

    @staticmethod
    def get_pricing_contact_with_followup(
        offset: int = 0, limit: int = 10, 
        time_period: str = "week", 
        from_date: str = None, 
        to_date: str = None):

        from datetime import datetime, timedelta
        import re
        
        # Get all comments that match our criteria
        comment_query = {
            "category": {"$in": ["Follow up", "Demo Request"]},
            "reportType": "Pricing Contact"
        }
        
        # Apply date filter based on time period
        now = datetime.now()
        
        if time_period == "today":
            start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
            end_of_day = now.replace(hour=23, minute=59, second=59, microsecond=999999)
            comment_query["followUpDate"] = {
                "$gte": start_of_day.isoformat(),
                "$lte": end_of_day.isoformat()
            }
            
        elif time_period == "week":
            start_of_week = now - timedelta(days=now.weekday())
            start_of_week = start_of_week.replace(hour=0, minute=0, second=0, microsecond=0)
            end_of_week = start_of_week + timedelta(days=6, hours=23, minutes=59, seconds=59)
            comment_query["followUpDate"] = {
                "$gte": start_of_week.isoformat(),
                "$lte": end_of_week.isoformat()
            }

        elif time_period == "month":
            start_of_month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            end_of_month = (start_of_month + timedelta(days=32)).replace(day=1) - timedelta(seconds=1)
            comment_query["followUpDate"] = {
                "$gte": start_of_month.isoformat(),
                "$lte": end_of_month.isoformat()
            }
        
        elif time_period == "custom" and from_date and to_date:
            start_date_str = f"{from_date}T00:00:00"
            end_date_str = f"{to_date}T23:59:59"
            comment_query["followUpDate"] = {
                "$gte": start_date_str,
                "$lte": end_date_str
            }
        
        matching_comments = list(mongo.db.comments.find(comment_query).sort("followUpDate", -1))
        
        # Group by user_id to get most recent comment per user
        recent_comments_by_user = {}
        for comment in matching_comments:
            user_id = comment.get("user_id")
            if user_id and user_id not in recent_comments_by_user:
                recent_comments_by_user[user_id] = comment
        
        # Get business partners for these user_ids
        user_ids = list(recent_comments_by_user.keys())
        if not user_ids:
            return [], 0
        
        # Sort user_ids by followUpDate of their recent comment
        user_ids_sorted = sorted(
            user_ids, 
            key=lambda uid: recent_comments_by_user[uid].get("followUpDate", ""), 
            reverse=True
        )
        
        total_count = len(user_ids_sorted)
        paginated_user_ids = user_ids_sorted[offset:offset + limit]
        
        from bson import ObjectId
        try:
            object_ids = [ObjectId(uid) for uid in paginated_user_ids]
        except:
            return [], total_count
        
        users = list(mongo.db.salesContact.find(
            {"_id": {"$in": object_ids}},
        ))
        
        users_sorted = sorted(
            users,
            key=lambda bp: paginated_user_ids.index(str(bp["_id"])),
            reverse=False
        )
        
        for bp in users_sorted:
            user_id_str = str(bp["_id"])
            if user_id_str in recent_comments_by_user:
                bp["latest_comment"] = [recent_comments_by_user[user_id_str]]
        
        return users_sorted, total_count