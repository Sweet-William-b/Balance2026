"""Strict numeric parsing; only correct O/I/l inside a numeric token."""
import re
from decimal import Decimal

NUMBER = r"[+-]?[0-9OIl]+(?:[.,][0-9OIl]+)?"
READING = re.compile(rf"^\s*({NUMBER})\s*((?i:m\s*g|g))?\s*$")


def parse_reading(text, unit=None, allow_integer=False):
    compact = text.strip().replace("−", "-").replace("，", ",")
    match = READING.fullmatch(compact)
    if not match:
        return None
    token, explicit_unit = match.groups()
    # A bare letter or a bare integer is not a display candidate.
    if not any(c.isdigit() for c in token) or not (allow_integer or explicit_unit or unit or "." in token or "," in token):
        return None
    corrected = token.translate(str.maketrans({"O": "0", "I": "1", "l": "1"})).replace(",", ".")
    value = float(corrected)
    # The LCD can space the two unit glyphs apart within one OCR text box.
    final_unit = ("".join(explicit_unit.split()).lower() if explicit_unit
                  else (unit or "").lower() or None)
    if final_unit not in (None, "g", "mg"):
        return None
    decimals = len(corrected.split(".")[1]) if "." in corrected else 0
    scale = Decimal("0.001") if final_unit == "mg" else Decimal(1)
    return {
        "raw_ocr": text, "corrected_ocr": corrected + (f" {final_unit}" if final_unit else ""),
        "value": value, "unit": final_unit,
        "display_value": corrected, "display_decimal_places": decimals,
        "value_g": float(Decimal(corrected) * scale) if final_unit else None,
        "resolution_g": float(Decimal(1).scaleb(-decimals) * scale) if final_unit else None,
    }


def box_union(a, b):
    return [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]


def prefer_reading(current, alternative):
    if current is None:
        return True
    # A visible decimal point alone does not establish that all digits survived.
    if alternative["display_decimal_places"] < current["display_decimal_places"]:
        return False
    digits = lambda r: sum(c.isdigit() for c in r["display_value"])
    if digits(alternative) < digits(current):
        return False
    return (alternative["display_decimal_places"] > current["display_decimal_places"]
            or alternative["unit"] is not None)


def attach_current_unit(reading, alternative):
    """Combine same-frame numeric and unit evidence without changing digits."""
    unit = alternative["unit"]
    return {**reading, **parse_reading(reading["raw_ocr"], unit),
            "bbox": box_union(reading["bbox"], alternative["bbox"]),
            "unit_recognition_source": "gray_current_unit"}


def unit_items(items, unit_min_confidence):
    """Return explicit units, including adjacent m and g boxes from this image."""
    joined = []
    consumed_g = set()
    for left in items:
        if left["text"].strip().lower() != "m" or left["confidence"] < unit_min_confidence:
            continue
        a = left["bbox"]
        for right in items:
            if right["text"].strip().lower() != "g" or right["confidence"] < unit_min_confidence:
                continue
            b = right["bbox"]
            h = max(a[3]-a[1], b[3]-b[1])
            if -.5*h <= b[0]-a[2] <= h and abs((a[1]+a[3]-b[1]-b[3])/2) <= h:
                joined.append({"text": "mg", "confidence": min(left["confidence"], right["confidence"]),
                               "bbox": box_union(a, b)})
                consumed_g.add(id(right))
    return [item for item in items + joined
            if id(item) not in consumed_g and re.sub(r"\s+", "", item["text"]).lower() in ("mg", "g")
            and item["confidence"] >= unit_min_confidence]


def attach_unit_items(reading, items, unit_min_confidence):
    if reading is None or reading.get("unit"):
        return reading
    x1, y1, x2, y2 = reading["number_bbox"]
    width, height = x2-x1, y2-y1
    units = []
    for item in unit_items(items, unit_min_confidence):
        a, b, c, d = item["bbox"]
        unit = re.sub(r"\s+", "", item["text"]).lower()
        if (-.15*height <= a-x2 <= min(width, 1.7*height)
                and .25*height <= d-b <= 1.2*height
                and abs(d-y2) <= .45*height):
            units.append((abs(a-x2), unit, item["bbox"]))
    if not units:
        return reading
    _, unit, bbox = min(units)
    return attach_current_unit(reading, {"unit": unit, "bbox": bbox})


def candidates(items, min_confidence=0.5, unit_min_confidence=0.3, allow_unitless_integer=False):
    explicit_units = unit_items(items, unit_min_confidence)
    found = []
    for item in items:
        parsed = parse_reading(item["text"], allow_integer=True)
        if not parsed or item["confidence"] < min_confidence:
            continue
        bbox = item["bbox"].copy()
        units = []
        unit_item = None
        if not parsed["unit"]:
            x1, y1, x2, y2 = bbox
            width, height = x2 - x1, y2 - y1
            for other in explicit_units:
                unit = re.sub(r"\s+", "", other["text"]).lower()
                ox1, oy1, ox2, oy2 = other["bbox"]
                if (unit in ("g", "mg") and other["confidence"] >= unit_min_confidence
                        and -height <= ox1 - x2 <= 2 * width
                        and abs((oy1 + oy2 - y1 - y2) / 2) <= height):
                    units.append((abs(ox1 - x2), other, unit))
            if units:
                _, other, unit = min(units, key=lambda x: x[0])
                unit_item = other
                parsed = parse_reading(item["text"], unit)
                bbox = box_union(bbox, other["bbox"])
        if not allow_unitless_integer and parsed["unit"] is None and not any(c in item["text"] for c in ".,"):
            continue
        evidence = {key: item[key] for key in ("recognition_source", "original_ocr_text",
                    "numeric_edge_evidence") if key in item}
        found.append({**parsed, **evidence, "bbox": bbox, "number_bbox": item["bbox"],
                      "confidence": item["confidence"],
                      "unit_recognition_source": unit_item.get("recognition_source", "ocr") if unit_item else "ocr"})
    return found
