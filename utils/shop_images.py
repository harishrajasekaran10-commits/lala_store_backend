# utils/shop_images.py
"""Shop images (logo, cover, hero slides, cover slides) stored in Cloudflare R2.

Files go into the shop's folder (the shop id is the products' sellerId):
    <shopId>/logo-<hash>.webp
    <shopId>/cover-<hash>.webp
    <shopId>/hero-<hash>.webp
    <shopId>/coverslide-<hash>.webp
and the shop document stores only the URL:
    /api/lalastore-image/r2/<shopId>/<file>.webp
(served from R2 by routes/lala_store_r2_image_routes.py).

URLs from /api/lalastore-product/upload-image (<shopId>/img-<random>.webp)
are accepted in these fields as well.
"""
from utils import product_images as pi

# (field, file name prefix)
_SIMPLE_FIELDS = (("shopLogo", "logo"), ("coverPhoto", "cover"))


def _to_url(folder, prefix, value):
    """data:image base64 -> uploaded WebP URL; anything else unchanged."""
    data = pi._decode_data_uri(value)
    if not data:
        return value
    return pi.key_to_url(pi._upload(folder, prefix, data))


def _slides(folder, prefix, slides):
    if not isinstance(slides, list):
        return slides
    out = []
    for s in slides:
        if isinstance(s, dict) and s.get("image"):
            s = {**s, "image": _to_url(folder, prefix, s["image"])}
        out.append(s)
    return out


def store_images(shop_id, changes: dict) -> dict:
    """Upload every base64 image in a shop update/insert to R2 (in place)."""
    folder = pi._safe_folder(shop_id)
    for field, prefix in _SIMPLE_FIELDS:
        if field not in changes:
            continue
        value = changes[field]
        if isinstance(value, list):  # some shops keep several cover photos
            changes[field] = [_to_url(folder, prefix, v) for v in value]
        else:
            changes[field] = _to_url(folder, prefix, value)
    if isinstance(changes.get("hero"), dict) and "slides" in changes["hero"]:
        changes["hero"] = {**changes["hero"],
                           "slides": _slides(folder, "hero", changes["hero"]["slides"])}
    if "coverSlides" in changes:
        changes["coverSlides"] = _slides(folder, "coverslide", changes["coverSlides"])
    return changes


def urls_in(doc: dict) -> list:
    """Every image value of a shop document (logo, covers, slides)."""
    vals = []
    for field, _ in _SIMPLE_FIELDS:
        v = (doc or {}).get(field)
        vals.extend(v if isinstance(v, list) else [v])
    for s in ((doc or {}).get("hero") or {}).get("slides") or []:
        if isinstance(s, dict):
            vals.append(s.get("image"))
    for s in (doc or {}).get("coverSlides") or []:
        if isinstance(s, dict):
            vals.append(s.get("image"))
    return [v for v in vals if isinstance(v, str) and v]


def keys_in(doc: dict) -> set:
    return {k for k in (pi.url_to_key(v) for v in urls_in(doc)
                        if not v.startswith("data:")) if k}


IMAGE_PROJECTION = {"shopLogo": 1, "coverPhoto": 1, "hero": 1, "coverSlides": 1}


def delete_unused(old_doc: dict, new_doc: dict = None) -> None:
    """Delete R2 files the shop used before but not any more."""
    pi.delete_keys(keys_in(old_doc) - keys_in(new_doc or {}))
