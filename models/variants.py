def _num(v, default=0):
    try:
        return float(v) if v not in (None, "") else default
    except (TypeError, ValueError):
        return default


def normalize_variants(raw):
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("variants must be an array")

    out = []
    for i, v in enumerate(raw):
        if not isinstance(v, dict):
            raise ValueError(f"variant[{i}] must be an object")
        
        size = str(v.get("size") or "").strip()
        color = str(v.get("color") or "").strip()
        
        # Allow the variant if it has at least ONE attribute (size, color, or custom attributes)
        attrs = v.get("attributes") or {}
        if not size and not color and not attrs:
            raise ValueError(f"variant[{i}] must have at least one attribute (size, color, or attributes)")

        price = _num(v.get("price"))
        if price <= 0:
            raise ValueError(f"variant[{i}].price must be > 0")

        status = v.get("status") or "Active"
        if status not in ("Active", "Draft", "Archived"):
            raise ValueError(f"variant[{i}].status invalid")

        out.append({
            "id": str(v.get("id") or i),
            "size": size,
            "color": color,
            "attributes": attrs,
            "mrp": _num(v.get("mrp")) or None,
            "offer": _num(v.get("offer")) or None,
            "price": price,
            "sellingPrice": _num(v.get("sellingPrice"), price),
            "stock": int(_num(v.get("stock"))),
            "barcode": str(v.get("barcode") or ""),
            "unit": str(v.get("unit") or ""),
            "taxFlow": v.get("taxFlow") or "Without Tax",
            "productFlow": v.get("productFlow") or "Direct Sale (No Vendor)",
            "purchasePrice": _num(v.get("purchasePrice")) or None,
            "gst": _num(v.get("gst")), "gstAmount": _num(v.get("gstAmount")),
            "cgst": _num(v.get("cgst")), "cgstAmount": _num(v.get("cgstAmount")),
            "sgst": _num(v.get("sgst")), "sgstAmount": _num(v.get("sgstAmount")),
            "igst": _num(v.get("igst")), "igstAmount": _num(v.get("igstAmount")),
            "vat": _num(v.get("vat")), "vatAmount": _num(v.get("vatAmount")),
            "status": status,
            "image": str(v.get("image") or ""),
        })

    # NEW VALIDATION: Check for duplicate full combinations (Size + Color + Attributes)
    seen_combos = set()
    for v in out:
        # Create a unique string for the combo, e.g. "m|blue" or "l|light green|cotton"
        combo_key = f"{v['size'].lower()}|{v['color'].lower()}|{str(v['attributes']).lower()}"
        
        if combo_key in seen_combos:
            raise ValueError(f"Duplicate variant combination found: Size={v['size']}, Color={v['color']}")
        seen_combos.add(combo_key)

    return out