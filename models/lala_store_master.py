# models/lala_store_master.py
# Master (default) categories and units for every storefront theme.
#
# Two collections, filled from MASTER_DATA below on startup:
#
#   lala_store_master_category  one document per theme + root category, in the
#                               same nested shape as lala_store_category (so a
#                               theme's set can be copied into a shop as-is):
#     { "_id": ObjectId, "theme": "bakery", "themeKey": "bakery",
#       "name": "Cakes", "nameKey": "cakes", "order": 0,
#       "children": [ { "id": "<rootId>.<objectId>", "name": "Cup Cakes",
#                       "nameKey": "cup cakes", "level": 1, "children": [] } ],
#       "CreateAt": ISODate }
#
#   lala_store_master_unit      one document per theme + unit:
#     { "_id": ObjectId, "theme": "bakery", "themeKey": "bakery",
#       "name": "dozen", "nameKey": "dozen", "order": 3, "CreateAt": ISODate }
#
# Theme ids are the frontend ones (src/themes/<folder>/index.ts -> id), e.g.
# "books", "Organic", "toy". Lookups ignore case (themeKey).
#
# Seeding only INSERTS what is missing (matched by theme + name), so it is
# safe on every startup, never duplicates, and never overwrites edits made
# in the database. Add a theme or a category here and restart to add it.
import logging
from datetime import datetime, timezone

import pymongo
from bson import ObjectId
from utils.database import mongo

log = logging.getLogger(__name__)

# theme id -> root categories (name, [sub-categories]) and units
MASTER_DATA = {
    "classic": {
        "categories": [
            ("Home Essentials", ["Kitchen", "Cleaning", "Storage"]),
            ("Personal Care", ["Bath & Body", "Hair Care", "Oral Care"]),
            ("Stationery", ["Notebooks", "Pens & Pencils"]),
            ("Gifts", []),
            ("Daily Needs", []),
        ],
        "units": ["pcs", "pack", "box", "set", "kg", "litre"],
    },
    "grocery": {
        "categories": [
            ("Fruits & Vegetables", ["Fresh Fruits", "Fresh Vegetables", "Leafy Greens"]),
            ("Staples", ["Rice", "Atta & Flours", "Dals & Pulses", "Oils & Ghee", "Sugar & Salt"]),
            ("Spices & Masala", ["Whole Spices", "Powdered Masala"]),
            ("Dairy & Eggs", ["Milk", "Curd & Paneer", "Butter & Cheese", "Eggs"]),
            ("Snacks & Beverages", ["Biscuits", "Namkeen", "Tea & Coffee", "Juices & Drinks"]),
            ("Household", ["Cleaning", "Detergents", "Pooja Needs"]),
        ],
        "units": ["kg", "g", "litre", "ml", "pcs", "pack", "dozen"],
    },
    "boutique": {
        "categories": [
            ("Women", ["Sarees", "Kurtis", "Lehengas", "Blouses", "Salwar Suits"]),
            ("Men", ["Shirts", "Kurtas", "Dhotis & Veshtis"]),
            ("Kids", ["Frocks", "Ethnic Wear"]),
            ("Fabrics", ["Silk", "Cotton", "Handloom"]),
            ("Accessories", ["Dupattas", "Stoles"]),
        ],
        "units": ["pcs", "set", "metre", "pair"],
    },
    "electronics": {
        "categories": [
            ("Mobiles & Accessories", ["Smartphones", "Chargers & Cables", "Cases & Covers", "Power Banks"]),
            ("Computers", ["Laptops", "Keyboards & Mice", "Storage Devices", "Printers"]),
            ("Audio", ["Earbuds", "Headphones", "Speakers"]),
            ("Home Appliances", ["Fans", "Lighting", "Kitchen Appliances"]),
            ("Wearables", ["Smart Watches", "Fitness Bands"]),
        ],
        "units": ["pcs", "set", "box", "pair", "metre"],
    },
    "bakery": {
        "categories": [
            ("Cakes", ["Birthday Cakes", "Cup Cakes", "Pastries", "Eggless Cakes"]),
            ("Breads", ["White Bread", "Brown Bread", "Buns"]),
            ("Cookies & Biscuits", []),
            ("Puffs & Snacks", []),
            ("Desserts", ["Brownies", "Muffins"]),
        ],
        "units": ["pcs", "kg", "g", "dozen", "box", "pack"],
    },
    "wellness": {
        "categories": [
            ("Ayurveda", ["Herbal Powders", "Herbal Oils", "Tablets & Capsules"]),
            ("Personal Care", ["Skin Care", "Hair Care", "Oral Care"]),
            ("Health Supplements", ["Vitamins", "Protein"]),
            ("Medical Devices", []),
            ("Beauty", ["Face", "Body"]),
        ],
        "units": ["pcs", "bottle", "ml", "g", "pack", "strip"],
    },
    "Organic": {
        "categories": [
            ("Organic Staples", ["Millets", "Rice", "Pulses", "Flours"]),
            ("Cold Pressed Oils", []),
            ("Fresh Produce", ["Fruits", "Vegetables"]),
            ("Natural Sweeteners", ["Jaggery", "Honey"]),
            ("Herbal Teas", []),
        ],
        "units": ["kg", "g", "litre", "ml", "pack", "bottle"],
    },
    "gift": {
        "categories": [
            ("Gift Hampers", []),
            ("Flowers & Bouquets", []),
            ("Personalised Gifts", ["Mugs", "Photo Frames", "Cushions"]),
            ("Occasions", ["Birthday", "Anniversary", "Wedding"]),
            ("Chocolates", []),
        ],
        "units": ["pcs", "set", "box"],
    },
    "jewellery": {
        "categories": [
            ("Gold", ["Necklaces", "Earrings", "Rings", "Bangles", "Chains"]),
            ("Silver", ["Anklets", "Rings", "Pooja Items"]),
            ("Diamond", ["Rings", "Earrings", "Pendants"]),
            ("Fashion Jewellery", []),
            ("Gemstones", []),
        ],
        "units": ["g", "pcs", "pair", "set"],
    },
    "toy": {
        "categories": [
            ("Soft Toys", []),
            ("Educational Toys", ["Puzzles", "Building Blocks", "Board Games"]),
            ("Outdoor Toys", []),
            ("Remote Control Toys", []),
            ("Dolls & Playsets", []),
            ("Baby Toys", []),
        ],
        "units": ["pcs", "set", "box"],
    },
    "atelier": {
        "categories": [
            ("Handmade Crafts", []),
            ("Pottery & Ceramics", []),
            ("Candles", []),
            ("Leather Goods", []),
            ("Textiles", ["Hand Knit", "Embroidery"]),
            ("Home Decor", []),
        ],
        "units": ["pcs", "set", "pair"],
    },
    "woods": {
        "categories": [
            ("Furniture", ["Sofas", "Beds", "Dining Tables", "Chairs", "Wardrobes"]),
            ("Home Decor", ["Wall Decor", "Showpieces"]),
            ("Lighting", ["Ceiling Lights", "Lamps"]),
            ("Furnishings", ["Curtains", "Cushion Covers", "Rugs"]),
            ("Storage", []),
        ],
        "units": ["pcs", "set", "sq.ft"],
    },
    "sweets": {
        "categories": [
            ("Traditional Sweets", ["Laddu", "Barfi", "Halwa", "Mysore Pak"]),
            ("Milk Sweets", ["Rasgulla", "Peda"]),
            ("Dry Fruit Sweets", []),
            ("Namkeen & Savouries", ["Mixture", "Murukku"]),
            ("Gift Boxes", []),
        ],
        "units": ["kg", "g", "pcs", "box"],
    },
    "footwear": {
        "categories": [
            ("Men", ["Formal Shoes", "Casual Shoes", "Sandals", "Slippers"]),
            ("Women", ["Heels", "Flats", "Sandals"]),
            ("Kids", []),
            ("Sports Shoes", []),
            ("Accessories", ["Socks", "Shoe Care"]),
        ],
        "units": ["pair", "pcs"],
    },
    "restaurant": {
        "categories": [
            ("Starters", ["Veg Starters", "Non-Veg Starters"]),
            ("Main Course", ["Biryani", "Curries", "Indian Breads"]),
            ("South Indian", ["Dosa", "Idli & Vada"]),
            ("Rice & Noodles", []),
            ("Desserts", []),
            ("Beverages", []),
        ],
        "units": ["plate", "pcs", "bowl", "ml", "litre"],
    },
    "fashion": {
        "categories": [
            ("Women", ["Dresses", "Tops", "Jeans", "Ethnic Wear"]),
            ("Men", ["T-Shirts", "Shirts", "Jeans", "Jackets"]),
            ("Kids", []),
            ("Accessories", ["Bags", "Belts", "Sunglasses", "Watches"]),
            ("Footwear", []),
        ],
        "units": ["pcs", "set", "pair"],
    },
    "cafe": {
        "categories": [
            ("Coffee", ["Espresso", "Cappuccino", "Latte", "Cold Coffee"]),
            ("Tea", ["Masala Chai", "Green Tea", "Iced Tea"]),
            ("Snacks", ["Sandwiches", "Burgers", "Fries"]),
            ("Bakery", ["Muffins", "Cookies", "Croissants"]),
            ("Shakes & Smoothies", []),
        ],
        "units": ["cup", "pcs", "plate", "ml"],
    },
    "books": {
        "categories": [
            ("Fiction", ["Novels", "Short Stories", "Classics"]),
            ("Non-Fiction", ["Biography", "Self Help", "History"]),
            ("Academic", ["School Books", "Competitive Exams", "Reference"]),
            ("Children's Books", []),
            ("Regional Language", ["Tamil", "Hindi"]),
            ("Stationery", ["Notebooks", "Pens", "Art Supplies"]),
        ],
        "units": ["pcs", "set", "pack"],
    },
}


def _key(s: str) -> str:
    return " ".join((s or "").split()).lower()


def _iso(dt) -> str:
    return dt.isoformat() if isinstance(dt, datetime) else ""


class LalaStoreMasterCategory:
    _indexes_ready = False

    @staticmethod
    def ensure_indexes():
        if LalaStoreMasterCategory._indexes_ready:
            return
        mongo.db.lala_store_master_category.create_index(
            [("themeKey", pymongo.ASCENDING), ("nameKey", pymongo.ASCENDING)], unique=True
        )
        LalaStoreMasterCategory._indexes_ready = True

    @staticmethod
    def seed_defaults() -> int:
        """Insert every missing root category from MASTER_DATA. Returns how many were added."""
        LalaStoreMasterCategory.ensure_indexes()
        col = mongo.db.lala_store_master_category
        now = datetime.now(timezone.utc)
        added = 0
        for theme, data in MASTER_DATA.items():
            for order, (name, subs) in enumerate(data["categories"]):
                root_id = ObjectId()
                children = [
                    {
                        "id": f"{root_id}.{ObjectId()}",
                        "name": sub,
                        "nameKey": _key(sub),
                        "level": 1,
                        "CreateAt": now,
                        "children": [],
                    }
                    for sub in subs
                ]
                try:
                    res = col.update_one(
                        {"themeKey": _key(theme), "nameKey": _key(name)},
                        {
                            "$setOnInsert": {
                                "_id": root_id,
                                "theme": theme,
                                "name": name,
                                "order": order,
                                "children": children,
                                "CreateAt": now,
                            }
                        },
                        upsert=True,
                    )
                    added += 1 if res.upserted_id else 0
                except pymongo.errors.DuplicateKeyError:
                    pass  # saved a moment ago by another worker
        return added

    @staticmethod
    def find_all(theme: str = None) -> list:
        """Flat list [{id, theme, name, parentId, level}] (same shape as the shop category list)."""
        LalaStoreMasterCategory.ensure_indexes()
        query = {"themeKey": _key(theme)} if theme else {}
        docs = mongo.db.lala_store_master_category.find(
            query, sort=[("themeKey", 1), ("order", 1), ("CreateAt", 1)]
        )
        out = []
        for d in docs:
            root_id = str(d["_id"])
            out.append({
                "id": root_id,
                "theme": d.get("theme", ""),
                "name": d.get("name", ""),
                "parentId": "",
                "level": 0,
                "createdAt": _iso(d.get("CreateAt")),
            })

            def walk(children, parent_id):
                for n in children:
                    out.append({
                        "id": n["id"],
                        "theme": d.get("theme", ""),
                        "name": n.get("name", ""),
                        "parentId": parent_id,
                        "level": n.get("level", 1),
                        "createdAt": _iso(n.get("CreateAt")),
                    })
                    walk(n.get("children", []), n["id"])

            walk(d.get("children", []), root_id)
        return out


class LalaStoreMasterUnit:
    _indexes_ready = False

    @staticmethod
    def ensure_indexes():
        if LalaStoreMasterUnit._indexes_ready:
            return
        mongo.db.lala_store_master_unit.create_index(
            [("themeKey", pymongo.ASCENDING), ("nameKey", pymongo.ASCENDING)], unique=True
        )
        LalaStoreMasterUnit._indexes_ready = True

    @staticmethod
    def seed_defaults() -> int:
        """Insert every missing unit from MASTER_DATA. Returns how many were added."""
        LalaStoreMasterUnit.ensure_indexes()
        col = mongo.db.lala_store_master_unit
        now = datetime.now(timezone.utc)
        added = 0
        for theme, data in MASTER_DATA.items():
            for order, name in enumerate(data["units"]):
                try:
                    res = col.update_one(
                        {"themeKey": _key(theme), "nameKey": _key(name)},
                        {"$setOnInsert": {"theme": theme, "name": name, "order": order, "CreateAt": now}},
                        upsert=True,
                    )
                    added += 1 if res.upserted_id else 0
                except pymongo.errors.DuplicateKeyError:
                    pass
        return added

    @staticmethod
    def find_all(theme: str = None) -> list:
        LalaStoreMasterUnit.ensure_indexes()
        query = {"themeKey": _key(theme)} if theme else {}
        docs = mongo.db.lala_store_master_unit.find(
            query, sort=[("themeKey", 1), ("order", 1), ("CreateAt", 1)]
        )
        return [
            {
                "_id": str(d["_id"]),
                "theme": d.get("theme", ""),
                "name": d.get("name", ""),
                "createdAt": _iso(d.get("CreateAt")),
            }
            for d in docs
        ]


def seed_master_data() -> tuple:
    """Fill both master collections. Returns (categories added, units added)."""
    return LalaStoreMasterCategory.seed_defaults(), LalaStoreMasterUnit.seed_defaults()


def master_themes() -> list:
    """[{theme, categories, units}]: how many root categories and units each theme has."""
    cats = mongo.db.lala_store_master_category.aggregate(
        [{"$group": {"_id": "$theme", "n": {"$sum": 1}}}]
    )
    units = mongo.db.lala_store_master_unit.aggregate(
        [{"$group": {"_id": "$theme", "n": {"$sum": 1}}}]
    )
    c = {d["_id"]: d["n"] for d in cats}
    u = {d["_id"]: d["n"] for d in units}
    return [
        {"theme": t, "categories": c.get(t, 0), "units": u.get(t, 0)}
        for t in sorted(set(c) | set(u), key=str.lower)
    ]
