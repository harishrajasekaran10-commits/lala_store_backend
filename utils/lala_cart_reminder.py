import os
import re
import threading
import time
import requests
from datetime import datetime, timezone, timedelta

from bson import ObjectId
from utils.database import mongo
from models.lala_store_customer import LalaStoreCustomer

# ---------- config (all optional, set in .env) ----------

PHONE_NUMBER_ID = os.environ.get("MY_STORE_PHONE_NUMBER_ID")
API_VERSION = os.environ.get("MY_STORE_API_VERSION", "v21.0")
ACCESS_TOKEN = os.environ.get("MY_STORE_ACCESS_TOKEN")
TEMPLATE_LANG = os.environ.get("TEMPLATE_LANG", "en_US")


CART_TEMPLATE = os.environ.get("CART_REMINDER_TEMPLATE", "order_waiting")
PRODUCT_PATH = os.environ.get("CART_REMINDER_PRODUCT_PATH", "product")


REMIND_AFTER_MIN = int(os.environ.get("CART_REMINDER_AFTER_MINUTES", 1))
MAX_AGE_HOURS = int(os.environ.get("CART_REMINDER_MAX_AGE_HOURS", "72"))
CHECK_EVERY_SEC = int(os.environ.get("CART_REMINDER_INTERVAL_SECONDS", 30))
ENABLED = os.environ.get("CART_REMINDER_ENABLED", "true").lower() == "true"

# no messages at night (India time)
IST = timezone(timedelta(hours=5, minutes=30))
QUIET_FROM, QUIET_TO = 21, 9


def _log(*a):
    print("[cart-reminder]", *a, flush=True)


def _in_quiet_hours() -> bool:
    h = datetime.now(IST).hour
    return h >= QUIET_FROM or h < QUIET_TO


def _oid(v):
    try:
        return ObjectId(str(v))
    except Exception:
        return None


def _clean(text, max_len=60) -> str:
    """WhatsApp template variables can't have newlines, tabs or 5+ spaces."""
    t = re.sub(r"[\r\n\t]+", " ", str(text or ""))
    t = re.sub(r" {2,}", " ", t).strip()
    if len(t) > max_len:
        t = t[: max_len - 1].rstrip() + "…"
    return t


def _digits(value) -> str:
    return re.sub(r"\D", "", str(value if value is not None else ""))


def to_whatsapp_number(raw, default_cc: str = "91") -> str:
    """Same logic as utils/lala_whatsapp.py"""
    digits = _digits(raw).lstrip("0")
    if len(digits) == 10:
        digits = default_cc + digits
    return digits if len(digits) >= 11 else ""


def _customer_doc(customer_id: str):
    """lala_store_customer record (its _id is the same as the cart's customerId)."""
    oid = _oid(customer_id)
    return mongo.db.lala_store_customer.find_one({"_id": oid}) if oid else None


def _mobile_of(customer_id: str, cart_doc: dict = None) -> str:
    """WhatsApp number of the cart owner.
    1) saved on the cart (works after logout)
    2) from a customer session (older carts, still logged in)
    3) from the customer record"""
    m = _digits((cart_doc or {}).get("mobile"))

    if not m:
        s = mongo.db.lala_store_customer_session.find_one(
            {"customerId": customer_id}, sort=[("CreateAt", -1)]
        )
        m = _digits((s or {}).get("mobile"))

    if not m:
        m = _digits((_customer_doc(customer_id) or {}).get("mobile"))

    return to_whatsapp_number(m)


def _name_of(mobile: str, customer_id: str) -> str:
    """First name of the buyer.
    1) any customer record of this mobile (10-digit id, 91+10-digit id, cart id)
    2) any customer record whose mobile ends with the same 10 digits
    3) latest order
    4) login mobile number (10 digits)"""
    last10 = mobile[-10:]
    name = ""

    # 1) customer records created from different mobile formats
    oids = []
    for v in (customer_id,):
        o = _oid(v)
        if o:
            oids.append(o)
    for m in (last10, "91" + last10):
        o = LalaStoreCustomer.oid_from_mobile(m)
        if o and o not in oids:
            oids.append(o)

    for d in mongo.db.lala_store_customer.find({"_id": {"$in": oids}}):
        n = (d.get("name") or "").strip()
        if n:
            name = n
            break

    # 2) any customer record with the same last 10 digits and a name
    if not name:
        d = mongo.db.lala_store_customer.find_one(
            {
                "mobile": {"$regex": last10 + "$"},
                "name": {"$nin": ["", None]},
            }
        )
        name = ((d or {}).get("name") or "").strip()

    # 3) latest order
    if not name:
        o = mongo.db.lala_store_order.find_one(
            {"mobile": {"$regex": last10 + "$"}},
            sort=[("_id", -1)],
        )
        name = ((o or {}).get("buyer") or "").strip()

    # 4) no name anywhere -> login mobile number
    if not name:
        return last10

    return _clean(name.split()[0].title(), 30)


def _products_of(lines):
    out = []
    col = mongo.db["lala_store_product"]
    for l in lines or []:
        pid = l.get("productId")
        oid = _oid(pid)
        if not oid:
            _log("  bad productId in cart:", pid)
            continue
        p = col.find_one({"_id": oid})
        if not p:
            _log(f"  product {pid} not found in 'lala_store_product'")
            continue
        status = p.get("status", "Active")
        if status != "Active":
            _log(f"  product {pid} skipped, status = {status}")
            continue
        out.append(p)
    return out


def _shop_name_of(seller_id) -> str:
    oid = _oid(seller_id)
    doc = None
    if oid:
        for coll in ("lala_store_shopname", "lala_store_shop"):
            doc = mongo.db[coll].find_one({"_id": oid})
            if doc:
                break
    doc = doc or {}
    return doc.get("shop") or doc.get("shopName") or doc.get("name") or "LALA MyStore"


def _send_template(to: str, body_params: list, button_suffix: str = None) -> bool:

    if not (PHONE_NUMBER_ID and ACCESS_TOKEN):
        _log("WhatsApp config missing (PHONE_NUMBER_ID / ACCESS_TOKEN)")
        return False

    url = f"https://graph.facebook.com/{API_VERSION}/{PHONE_NUMBER_ID}/messages"

    def clean(v):
        return " ".join(str(v).split())

    # The template has NO URL button, so the URL goes in as body variable {{4}}
    params = list(body_params)
    if button_suffix:
        params.append(button_suffix)   # {{4}} = order details URL

    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "template",
        "template": {
            "name": CART_TEMPLATE,                # "order_waiting"
            "language": {"code": TEMPLATE_LANG},  # "en_US"
            "components": [
                {
                    "type": "body",
                    "parameters": [{"type": "text", "text": clean(p)} for p in params],
                }
            ],
        },
    }


    try:
        r = requests.post(
            url,
            json=payload,
            headers={
                "Authorization": f"Bearer {ACCESS_TOKEN}",
                "Content-Type": "application/json",
            },
            timeout=20,
        )
        if r.status_code not in (200, 201):
            _log("send FAILED:", r.status_code, r.text)
            return False
        _log("accepted by Meta:", to, r.text)
        return True
    except Exception as e:
        _log("send error:", e)
        return False


def run_cart_reminders(only_mobile: str = None) -> int:
    """One pass. Returns how many reminders were sent.

    Each product is reminded only ONCE (saved in cart.remindedProducts).

    only_mobile="9677160325"  -> TEST MODE: sends to that one customer's cart
    right now, ignoring the wait time, the quiet hours and 'already sent'.
    """
    forced = bool(only_mobile)

    if not forced and _in_quiet_hours():
        _log("quiet hours (9 pm - 9 am IST), skipping this pass")
        return 0

    col = mongo.db.lala_store_customer_cart
    now = datetime.now(timezone.utc)

    if forced:
        cid_oid = LalaStoreCustomer.oid_from_mobile(only_mobile)
        candidates = list(col.find({"_id": str(cid_oid)})) if cid_oid else []
        if not candidates:
            _log(f"TEST: no saved cart found for {only_mobile}")
    else:
        newest = now - timedelta(minutes=REMIND_AFTER_MIN)
        oldest = now - timedelta(hours=MAX_AGE_HOURS)
        candidates = list(
            col.find(
                {
                    "lines.0": {"$exists": True},
                    "UpdateAt": {"$lte": newest, "$gte": oldest},
                    "$expr": {
                        "$or": [
                            {"$eq": [{"$type": "$reminderSentAt"}, "missing"]},
                            {"$lt": ["$reminderSentAt", "$UpdateAt"]},
                        ]
                    },
                }
            ).limit(200)
        )
        if candidates:
            _log(f"{len(candidates)} cart(s) due for a reminder")

    sent = 0
    for doc in candidates:
        cid = doc["_id"]

        if forced:
            if not doc.get("lines"):
                _log(f"TEST: cart {cid} is empty (lines = []), nothing to remind")
                continue
        else:
            # Claim atomically, so two workers never send the same reminder
            claim = col.update_one(
                {
                    "_id": cid,
                    "UpdateAt": doc["UpdateAt"],
                    "$or": [
                        {"reminderSentAt": {"$exists": False}},
                        {"reminderSentAt": {"$lt": doc["UpdateAt"]}},
                    ],
                },
                {"$set": {"reminderSentAt": now}},
            )
            if claim.modified_count != 1:
                continue

        # Only products that were never reminded before (test mode ignores this)
        lines = doc.get("lines") or []
        if not forced:
            done = set(doc.get("remindedProducts") or [])
            lines = [l for l in lines if str(l.get("productId")) not in done]
            if not lines:
                _log(f"cart {cid}: SKIPPED, all products were already reminded")
                continue

        mobile = _mobile_of(cid, doc)
        if not mobile:
            _log(f"cart {cid}: SKIPPED, no mobile number found")
            continue

        products = _products_of(lines)
        if not products:
            _log(f"cart {cid}: SKIPPED, no active products found for its lines")
            continue

        # {{3}} -> "Red Shirt"  or  "Red Shirt and 2 more items"
        first = _clean(products[0].get("name") or "your item", 40)
        extra = len(products) - 1
        product_text = (
            first
            if extra <= 0
            else f"{first} and {extra} more item{'s' if extra > 1 else ''}"
        )

        customer_name = _name_of(mobile, cid)                               # {{1}}
        shop_name = _clean(_shop_name_of(products[0].get("sellerId")), 40)  # {{2}}


        def _slugify(name: str) -> str:
            # "Harish Stores" -> "harish-stores" (valid subdomain)
            return re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")

        shop_slug = _slugify(shop_name)

        button_suffix = f"https://{shop_slug}.lalamystore.com/{PRODUCT_PATH}/{products[0]['_id']}"

        _log(f"cart {cid}: sending to {mobile} | {customer_name} | {shop_name} | "
             f"{product_text} | /{button_suffix}")

        if _send_template(mobile, [customer_name, shop_name, product_text], button_suffix):
            sent += 1
            if not forced:
                # remember these products, so they are never reminded again
                col.update_one(
                    {"_id": cid},
                    {"$addToSet": {"remindedProducts": {
                        "$each": [str(p["_id"]) for p in products]
                    }}},
                )
        elif not forced:
            # allow a retry on the next pass
            col.update_one({"_id": cid}, {"$unset": {"reminderSentAt": ""}})
    return sent


_started = False


def start_cart_reminder_scheduler():
    """Call once at app startup."""
    global _started
    if _started or not ENABLED:
        return
    _started = True

    def loop():
        time.sleep(30)
        while True:
            try:
                n = run_cart_reminders()
                if n:
                    _log(f"sent {n}")
            except Exception as e:
                _log("pass failed:", e)
            time.sleep(CHECK_EVERY_SEC)

    threading.Thread(target=loop, daemon=True, name="cart-reminder").start()