from utils.database import mongo
from datetime import datetime, timezone
import pymongo
from bson import ObjectId
from pymongo.errors import DuplicateKeyError
import logging

log = logging.getLogger(__name__)

MAX_LEVEL = 5  # root = 0, then L1 .. L5

# ---------------------------------------------------------------------------
# One MongoDB document per ROOT category. Every sub-category lives inside the
# parent's "children" array (nested up to 5 levels):
#
# {
#   "_id": ObjectId("665f..."),
#   "sellerId": "abc",
#   "name": "clothing", "nameKey": "clothing",
#   "CreateAt": ISODate(...),
#   "children": [
#     { "id": "665f....", "name": "mens wear", "nameKey": "mens wear",
#       "level": 1, "CreateAt": ISODate(...),
#       "children": [
#         { "id": "...", "name": "shirts", "level": 2, "children": [ ... ] }
#       ] },
#     { "id": "...", "name": "womens wear", "level": 1, "children": [] }
#   ]
# }
# ---------------------------------------------------------------------------


class CategoryConflict(ValueError):
    """Same name already exists under the same parent. Route returns 409."""


class CategoryNotFound(LookupError):
    """Category does not exist. Route returns 404."""


def _oid(value: str) -> ObjectId:
    try:
        return ObjectId(value)
    except Exception:
        raise CategoryNotFound("Category not found")


def _clean_name(name: str) -> str:
    name = " ".join((name or "").split())  # trim + collapse extra spaces
    if len(name) < 2:
        raise ValueError("Category name needs at least 2 characters")
    if len(name) > 40:
        raise ValueError("Category name can be at most 40 characters")
    return name


def _find(children: list, node_id: str):
    """Find a node anywhere in the nested tree. Returns (node, siblings_list) or None."""
    for n in children:
        if n.get("id") == node_id:
            return n, children
        hit = _find(n.get("children", []), node_id)
        if hit:
            return hit
    return None


def _find_parent_id(children: list, node_id: str, current_parent_id: str) -> str:
    """Find the parent ID of a specific node in the nested tree."""
    for n in children:
        if n.get("id") == node_id:
            return current_parent_id
        hit = _find_parent_id(n.get("children", []), node_id, n["id"])
        if hit:
            return hit
    return None


def _find_root_by_node_id(col, node_id: str) -> dict:
    """Finds the root document that contains the given child ID up to level 5."""
    return col.find_one({
        "$or": [
            {"children.id": node_id},
            {"children.children.id": node_id},
            {"children.children.children.id": node_id},
            {"children.children.children.children.id": node_id},
            {"children.children.children.children.children.id": node_id},
        ]
    })


def _count(node: dict) -> int:
    return 1 + sum(_count(c) for c in node.get("children", []))


def _has_name(siblings: list, name_key: str, skip_id: str = None) -> bool:
    return any(
        s.get("nameKey") == name_key and s.get("id") != skip_id for s in siblings
    )


def _save_children(col, root: dict):
    res = col.update_one(
        {"_id": root["_id"]}, {"$set": {"children": root.get("children", [])}}
    )
    if res.matched_count == 0:
        raise CategoryNotFound("Category not found")


def _iso(dt) -> str:
    return dt.isoformat() if dt else ""


def _root_entry(doc: dict) -> dict:
    return {
        "id": str(doc["_id"]),
        "sellerId": doc.get("sellerId", ""),
        "name": doc.get("name", ""),
        "parentId": "",
        "level": 0,
        "createdAt": _iso(doc.get("CreateAt")),
    }


def _node_entry(seller_id: str, node: dict, parent_id: str) -> dict:
    return {
        "id": node["id"],
        "sellerId": seller_id,
        "name": node.get("name", ""),
        "parentId": parent_id,
        "level": node.get("level", 1),
        "createdAt": _iso(node.get("CreateAt")),
    }


def _flatten(root: dict) -> list:
    """Nested document -> flat list [{id, name, parentId, level}] (same shape the frontend uses)."""
    seller_id = root.get("sellerId", "")
    root_id = str(root["_id"])
    out = [_root_entry(root)]

    def walk(children: list, parent_id: str):
        for n in children:
            out.append(_node_entry(seller_id, n, parent_id))
            walk(n.get("children", []), n["id"])

    walk(root.get("children", []), root_id)
    return out


class LalaStoreCategory:
    _indexes_ready = False

    @staticmethod
    def _migrate(col):
        """Old flat sub-category documents (parentId set) are moved inside their parent's children array."""
        docs = list(col.find({}))
        flat = [d for d in docs if d.get("parentId")]
        if flat:
            roots = {str(d["_id"]): d for d in docs if not d.get("parentId")}
            placed = {}  # old flat id -> (new node, root id)
            for d in sorted(flat, key=lambda x: x.get("level", 1)):
                pid = d["parentId"]
                if pid in roots:
                    root_id = pid
                    siblings = roots[pid].setdefault("children", [])
                elif pid in placed:
                    pnode, root_id = placed[pid]
                    siblings = pnode["children"]
                else:
                    continue  # parent no longer exists, drop the orphan
                node = {
                    "id": str(ObjectId()),
                    "name": d.get("name", ""),
                    "nameKey": d.get("nameKey", (d.get("name", "")).lower()),
                    "level": d.get("level", 1),
                    "CreateAt": d.get("CreateAt"),
                    "children": [],
                }
                siblings.append(node)
                placed[str(d["_id"])] = (node, root_id)

            for r in roots.values():
                col.update_one(
                    {"_id": r["_id"]}, {"$set": {"children": r.get("children", [])}}
                )
            col.delete_many({"_id": {"$in": [d["_id"] for d in flat]}})

        col.update_many({"children": {"$exists": False}}, {"$set": {"children": []}})
        col.update_many({}, {"$unset": {"parentId": "", "level": ""}})

    @staticmethod
    def ensure_indexes():
        """Root names are unique per seller. Sub-category names are unique per parent (checked in code).
        Any problem here is logged but never stops a category from being saved."""
        if LalaStoreCategory._indexes_ready:
            return
        col = mongo.db.lala_store_category
        try:
            LalaStoreCategory._migrate(col)
        except Exception:
            log.exception("lala_store_category: migration failed")
        try:
            col.drop_index("sellerId_1_parentId_1_nameKey_1")
        except Exception:
            pass  # index does not exist - fine
        try:
            col.create_index(
                [("sellerId", pymongo.ASCENDING), ("nameKey", pymongo.ASCENDING)],
                unique=True,
            )
        except Exception:
            log.exception("lala_store_category: could not create unique index")
        LalaStoreCategory._indexes_ready = True

    @staticmethod
    def create(seller_id: str, name: str, parent_id: str = "") -> dict:
        seller_id = (seller_id or "").strip()
        parent_id = (parent_id or "").strip()
        if not seller_id:
            raise ValueError("sellerId is required")
        name = _clean_name(name)
        name_key = name.lower()

        LalaStoreCategory.ensure_indexes()
        col = mongo.db.lala_store_category
        now = datetime.now(timezone.utc)

        # ---- new root category ----
        if not parent_id:
            doc = {
                "sellerId": seller_id,
                "name": name,
                "nameKey": name_key,
                "CreateAt": now,
                "children": [],
            }
            try:
                result = col.insert_one(doc)
            except DuplicateKeyError:
                raise CategoryConflict("This category already exists here")
            doc["_id"] = result.inserted_id
            return _root_entry(doc)

        # ---- new sub-category inside its parent ----
        # Try to find the parent as a root first
        root = col.find_one({"_id": _oid(parent_id), "sellerId": seller_id})
        
        # If not a root, find it as a nested child
        if not root:
            root = _find_root_by_node_id(col, parent_id)
            if root and root.get("sellerId") != seller_id:
                root = None

        if not root:
            raise ValueError("Parent category not found")

        root_id = str(root["_id"])
        if parent_id == root_id:
            parent_level = 0
            siblings = root.setdefault("children", [])
        else:
            hit = _find(root.get("children", []), parent_id)
            if not hit:
                raise ValueError("Parent category not found")
            parent_node, _ = hit
            parent_level = int(parent_node.get("level", 1))
            siblings = parent_node.setdefault("children", [])

        level = parent_level + 1
        if level > MAX_LEVEL:
            raise ValueError("You can add at most 5 sub-category levels")
        if _has_name(siblings, name_key):
            raise CategoryConflict("This category already exists here")

        node = {
            "id": str(ObjectId()),
            "name": name,
            "nameKey": name_key,
            "level": level,
            "CreateAt": now,
            "children": [],
        }
        siblings.append(node)
        _save_children(col, root)
        return _node_entry(seller_id, node, parent_id)

    @staticmethod
    def rename(category_id: str, name: str) -> dict:
        name = _clean_name(name)
        name_key = name.lower()
        LalaStoreCategory.ensure_indexes()
        col = mongo.db.lala_store_category

        # Try to find the category as a root
        root = col.find_one({"_id": _oid(category_id)})
        
        # If not a root, find it as a nested child
        if not root:
            root = _find_root_by_node_id(col, category_id)

        if not root:
            raise CategoryNotFound("Category not found")

        # root category
        if category_id == str(root["_id"]):
            try:
                doc = col.find_one_and_update(
                    {"_id": root["_id"]},
                    {"$set": {"name": name, "nameKey": name_key}},
                    return_document=pymongo.ReturnDocument.AFTER,
                )
            except DuplicateKeyError:
                raise CategoryConflict("This category already exists here")
            return _root_entry(doc)

        # sub-category inside the nested array
        hit = _find(root.get("children", []), category_id)
        if not hit:
            raise CategoryNotFound("Category not found")
        node, siblings = hit
        if _has_name(siblings, name_key, skip_id=node["id"]):
            raise CategoryConflict("This category already exists here")

        node["name"] = name
        node["nameKey"] = name_key
        _save_children(col, root)
        
        # Find the real parent id for the response
        parent_id = _find_parent_id(root.get("children", []), category_id, str(root["_id"]))
        return _node_entry(root.get("sellerId", ""), node, parent_id or str(root["_id"]))

    @staticmethod
    def delete(category_id: str) -> int:
        """Deletes the category and every sub-category nested under it. Returns how many were removed."""
        col = mongo.db.lala_store_category
        
        # Try to find the category as a root
        root = col.find_one({"_id": _oid(category_id)})
        
        # If not a root, find it as a nested child
        if not root:
            root = _find_root_by_node_id(col, category_id)

        if not root:
            raise CategoryNotFound("Category not found")

        # root category: the whole document (with all nested children) goes
        if category_id == str(root["_id"]):
            removed = 1 + sum(_count(c) for c in root.get("children", []))
            col.delete_one({"_id": root["_id"]})
            return removed

        # sub-category: remove it from its parent's array
        hit = _find(root.get("children", []), category_id)
        if not hit:
            raise CategoryNotFound("Category not found")
        node, siblings = hit
        removed = _count(node)
        siblings.remove(node)
        _save_children(col, root)
        return removed

    @staticmethod
    def find_all(seller_id: str = None):
        """Returns a flat list (parentId + level on every item), built from the nested documents."""
        LalaStoreCategory.ensure_indexes()
        query = {"sellerId": seller_id} if seller_id else {}
        docs = mongo.db.lala_store_category.find(
            query, sort=[("CreateAt", pymongo.ASCENDING)]
        )
        out = []
        for d in docs:
            out.extend(_flatten(d))
        return out