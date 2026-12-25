from utils.database import mongo
from datetime import datetime, timezone, timedelta
import secrets
import hashlib
import hmac

OTP_EXPIRY_SECONDS = 300      # OTP is valid for 5 minutes
OTP_LENGTH = 6
OTP_MAX_ATTEMPTS = 5          # wrong tries allowed per OTP
OTP_RESEND_COOLDOWN = 30      # seconds between two OTP requests for one number
OTP_VERIFIED_SECONDS = 900    # after a correct OTP, the number stays "verified" for 15 min


def generate_otp() -> str:
    """Generate a secure 6-digit OTP (leading zeros allowed)."""
    return "".join(str(secrets.randbelow(10)) for _ in range(OTP_LENGTH))


def hash_otp(otp: str) -> str:
    """Hash the OTP for storage."""
    return hashlib.sha256(otp.encode()).hexdigest()


def _aware(dt):
    """PyMongo returns naive datetimes (UTC). Make them timezone-aware."""
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


class LalaStoreOtp:
    @staticmethod
    def create(mobile: str) -> str:
        """Create and store a new OTP for the given mobile number."""
        mobile = (mobile or "").strip()
        if not mobile:
            raise ValueError("Mobile number is required")

        now = datetime.now(timezone.utc)

        # Resend cooldown (stops SMS spam)
        existing = mongo.db.lala_store_otp.find_one({"mobile": mobile})
        if existing:
            created = _aware(existing.get("CreateAt"))
            if created and (now - created).total_seconds() < OTP_RESEND_COOLDOWN:
                wait = int(OTP_RESEND_COOLDOWN - (now - created).total_seconds()) + 1
                raise ValueError(f"Please wait {wait}s before requesting another OTP")

        otp = generate_otp()
        expires_at = now + timedelta(seconds=OTP_EXPIRY_SECONDS)

        # Upsert: replace any existing OTP for this mobile
        mongo.db.lala_store_otp.update_one(
            {"mobile": mobile},
            {
                "$set": {
                    "mobile": mobile,
                    "otpHash": hash_otp(otp),
                    "expiresAt": expires_at,
                    "attempts": 0,
                    "verified": False,
                    "CreateAt": now,
                },
                "$unset": {"verifiedUntil": ""},
            },
            upsert=True,
        )

        return otp

    @staticmethod
    def verify(mobile: str, otp: str) -> bool:
        """Verify the OTP. On success the number is marked verified for a while."""
        mobile = (mobile or "").strip()
        otp = (otp or "").strip()

        if not mobile or not otp:
            return False

        doc = mongo.db.lala_store_otp.find_one({"mobile": mobile})
        if not doc or doc.get("verified"):
            return False

        expires_at = _aware(doc.get("expiresAt"))
        if expires_at and expires_at < datetime.now(timezone.utc):
            mongo.db.lala_store_otp.delete_one({"mobile": mobile})
            return False

        if doc.get("attempts", 0) >= OTP_MAX_ATTEMPTS:
            mongo.db.lala_store_otp.delete_one({"mobile": mobile})
            return False

        mongo.db.lala_store_otp.update_one(
            {"mobile": mobile}, {"$inc": {"attempts": 1}}
        )

        if hmac.compare_digest(doc.get("otpHash", ""), hash_otp(otp)):
            # The OTP can't be reused, but the number is now verified
            mongo.db.lala_store_otp.update_one(
                {"mobile": mobile},
                {
                    "$set": {
                        "otpHash": "",
                        "verified": True,
                        "verifiedUntil": datetime.now(timezone.utc)
                        + timedelta(seconds=OTP_VERIFIED_SECONDS),
                    }
                },
            )
            return True

        return False

    @staticmethod
    def is_verified(mobile: str) -> bool:
        """True if this number passed OTP verification recently."""
        doc = mongo.db.lala_store_otp.find_one(
            {
                "mobile": (mobile or "").strip(),
                "verified": True,
                "verifiedUntil": {"$gt": datetime.now(timezone.utc)},
            }
        )
        return doc is not None

    @staticmethod
    def consume_verified(mobile: str):
        """Use up the verification (after login or shop creation)."""
        mongo.db.lala_store_otp.delete_one({"mobile": (mobile or "").strip()})

    @staticmethod
    def cleanup_expired():
        """Remove expired OTPs (can be called periodically)."""
        mongo.db.lala_store_otp.delete_many(
            {
                "expiresAt": {"$lt": datetime.now(timezone.utc)},
                "verified": {"$ne": True},
            }
        )