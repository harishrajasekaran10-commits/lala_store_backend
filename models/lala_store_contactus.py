
from utils.database import mongo
from datetime import datetime, timezone


class Contactus:
    def __init__(
        self,
        fullName: str,
        email: str,
        phone: str,
        shopName: str,
        message: str,
        CreateAt: datetime = None,
        UpdateAt: datetime = None,
    ):
        self.fullName = fullName
        self.email = email
        self.phone = phone
        self.shopName = shopName
        self.message = message
        self.CreateAt = CreateAt or datetime.now(timezone.utc)
        self.UpdateAt = UpdateAt
        self.creation_date = datetime.now(timezone.utc)

    def json(self):
        return {
            "fullName": self.fullName,
            "email": self.email,
            "phone": self.phone,
            "shopName": self.shopName,
            "message": self.message,
            "CreateAt": self.CreateAt,
            "UpdateAt": self.UpdateAt,
            "creation_date": self.creation_date,
        }

    @classmethod
    def from_json(cls, json_data):
        return cls(
            fullName=json_data["fullName"],
            email=json_data["email"],
            phone=json_data["phone"],
            shopName=json_data["shopName"],
            message=json_data["message"],
            CreateAt=json_data.get("CreateAt"),
            UpdateAt=json_data.get("UpdateAt"),
        )

    def save(self):
        return mongo.db.lala_store_Contactus.insert_one(self.json())
