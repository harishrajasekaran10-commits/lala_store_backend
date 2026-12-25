from utils.database import mongo
from datetime import datetime, timezone
import hashlib, re
from bson import ObjectId

# A customer counts as "online" if the store pinged within this many seconds
# (150 leaves room for browsers slowing timers in background tabs)
ONLINE_WINDOW_SECONDS = 150


class LalaStoreCustomer:
    @staticmethod
    def normalize_mobile(mobile: str) -> str:
        digits = re.sub(r"\D", "", mobile or "")
        return digits[-13:] if len(digits) > 13 else digits

    @staticmethod
    def oid_from_mobile(mobile: str):
        norm = LalaStoreCustomer.normalize_mobile(mobile)
        if not norm:
            return None
        return ObjectId(hashlib.sha256(norm.encode("utf-8")).digest()[:12])

    @staticmethod
    def find_or_create(name: str, mobile: str, address: str = "", landmark: str = ""):
        oid = LalaStoreCustomer.oid_from_mobile(mobile)
        if oid is None:
            raise ValueError("Invalid mobile number")
        now = datetime.now(timezone.utc)
        mongo.db.lala_store_customer.update_one(
            {"_id": oid},
            {
                "$set": {"name": name, "address": address, "landmark": landmark, "UpdateAt": now},
                "$setOnInsert": {"mobile": LalaStoreCustomer.normalize_mobile(mobile), "CreateAt": now},
            },
            upsert=True,
        )
        return str(oid)

    @staticmethod
    def touch_login(mobile: str, name: str = ""):
        """Called on every OTP login: saves the customer (with mobile) and marks them online now."""
        oid = LalaStoreCustomer.oid_from_mobile(mobile)
        if oid is None:
            return
        now = datetime.now(timezone.utc)
        on_insert = {
            "mobile": LalaStoreCustomer.normalize_mobile(mobile),
            "CreateAt": now,
            "firstLoginAt": now,
        }
        set_fields = {"lastLoginAt": now, "lastSeenAt": now}
        if name:
            set_fields["name"] = name
        else:
            on_insert["name"] = ""
        mongo.db.lala_store_customer.update_one(
            {"_id": oid},
            {
                "$set": set_fields,
                "$inc": {"loginCount": 1},
                "$setOnInsert": on_insert,
            },
            upsert=True,
        )

    @staticmethod
    def touch_seen(mobile: str):
        """Heartbeat from the online store: the customer is using the store right now."""
        oid = LalaStoreCustomer.oid_from_mobile(mobile)
        if oid is None:
            return
        mongo.db.lala_store_customer.update_one(
            {"_id": oid},
            {"$set": {"lastSeenAt": datetime.now(timezone.utc)}},
        )

    @staticmethod
    def set_name(mobile: str, name: str):
        oid = LalaStoreCustomer.oid_from_mobile(mobile)
        if oid is None:
            return
        mongo.db.lala_store_customer.update_one(
            {"_id": oid},
            {"$set": {"name": name, "UpdateAt": datetime.now(timezone.utc)}},
        )

    @staticmethod
    def list_online():
        """Every customer who logged in on the online store, with name, mobile and
        `online` = True only while the store has pinged in the last ONLINE_WINDOW_SECONDS."""
        now = datetime.now(timezone.utc)

        def aware(dt):
            if dt is not None and dt.tzinfo is None:
                return dt.replace(tzinfo=timezone.utc)
            return dt

        def iso(dt):
            dt = aware(dt)
            return dt.isoformat() if dt else ""

        rows, seen = [], set()

        for d in mongo.db.lala_store_customer.find({"lastLoginAt": {"$exists": True}}):
            cid = str(d["_id"])
            seen.add(cid)
            last_seen = aware(d.get("lastSeenAt")) or aware(d.get("lastLoginAt"))
            online = bool(last_seen and (now - last_seen).total_seconds() <= ONLINE_WINDOW_SECONDS)
            rows.append({
                "id": cid,
                "mobile": d.get("mobile", ""),
                "name": d.get("name", "") or "",
                "firstSeen": iso(d.get("firstLoginAt") or d.get("CreateAt")),
                "lastLogin": iso(d.get("lastLoginAt")),
                "lastSeen": iso(last_seen),
                "logins": d.get("loginCount", 1),
                "online": online,
            })

        # customers who logged in before login tracking existed (only a session exists)
        for s in mongo.db.lala_store_customer_session.find({}):
            cid = s.get("customerId")
            if not cid or cid in seen:
                continue
            seen.add(cid)
            rows.append({
                "id": cid,
                "mobile": s.get("mobile", ""),
                "name": "",
                "firstSeen": iso(s.get("CreateAt")),
                "lastLogin": iso(s.get("CreateAt")),
                "lastSeen": iso(s.get("CreateAt")),
                "logins": 1,
                "online": False,
            })

        rows.sort(key=lambda r: r["lastSeen"], reverse=True)   # newest activity first
        rows.sort(key=lambda r: r["online"], reverse=True)     # online now on top
        return rows