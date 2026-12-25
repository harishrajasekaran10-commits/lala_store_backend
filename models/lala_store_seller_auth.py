
from datetime import datetime, timezone, timedelta
import hashlib
import secrets

from utils.database import mongo


SELLER_SESSION_DAYS = 30


class LalaStoreSellerSession:

    COLLECTION = "lala_store_seller_session"

    @staticmethod
    def _hash_token(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    @staticmethod
    def create(seller_id: str) -> str:
        """Create a secure seller session and return its raw token."""

        if not seller_id:
            raise ValueError("Seller ID is required")

        now = datetime.now(timezone.utc)
        token = secrets.token_urlsafe(32)

        collection = mongo.db[LalaStoreSellerSession.COLLECTION]

        collection.create_index(
            "tokenHash",
            unique=True
        )

        collection.create_index(
            "expiresAt",
            expireAfterSeconds=0
        )

        collection.insert_one({
            "sellerId": str(seller_id),
            "tokenHash": LalaStoreSellerSession._hash_token(token),
            "createdAt": now,
            "expiresAt": now + timedelta(days=SELLER_SESSION_DAYS),
        })

        return token

    @staticmethod
    def find(token: str):
        """Find a valid seller session using its raw token."""

        if not token:
            return None

        collection = mongo.db[LalaStoreSellerSession.COLLECTION]

        session = collection.find_one({
            "tokenHash": LalaStoreSellerSession._hash_token(token),
            "expiresAt": {"$gt": datetime.now(timezone.utc)}
        })

        if not session:
            return None

        return {
            "sellerId": session["sellerId"]
        }

    @staticmethod
    def delete(token: str):
        """Revoke a seller session."""

        if not token:
            return

        mongo.db[LalaStoreSellerSession.COLLECTION].delete_one({
            "tokenHash": LalaStoreSellerSession._hash_token(token)
        })
