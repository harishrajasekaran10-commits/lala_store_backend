
from utils.database import mongo
from datetime import datetime, timezone


class Support:
    def __init__(
        self,
        name: str,
        email: str,
        message: str,
        phone: str,
        CreateAt: datetime = None,
        UpdateAt: datetime = None,
    ):
        self.name = name
        self.email = email
        self.message = message
        self.phone = phone
        self.CreateAt = CreateAt or datetime.now(timezone.utc)
        self.UpdateAt = UpdateAt
        self.creation_date = datetime.now(timezone.utc)

    def json(self):
        return {
            "name": self.name,
            "email": self.email,
            "message": self.message,
            "phone": self.phone,
            "CreateAt": self.CreateAt,
            "UpdateAt": self.UpdateAt,
            "creation_date": self.creation_date,
        }

    @classmethod
    def from_json(cls, json_data):
        return cls(
            name=json_data["name"],
            email=json_data["email"],
            message=json_data["message"],
            phone=json_data["phone"],
            CreateAt=json_data.get("CreateAt"),
            UpdateAt=json_data.get("UpdateAt"),
        )

    def save(self):
        return mongo.db.lala_store_Support.insert_one(self.json())
