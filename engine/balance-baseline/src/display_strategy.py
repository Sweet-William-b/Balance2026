"""Geometry/preprocessing policy; never derives a displayed numerical value."""

import re

from .reading_parser import box_union


def compact_proposal(reading, config):
    box = reading["number_bbox"]
    return (config.get("compact_display_recovery", True)
            and reading.get("display_decimal_places") == 0
            and reading.get("value", 1) != 0
            and len(reading["display_value"].lstrip("+-")) >= config.get("integer_proposal_min_digits", 4)
            and box[3] - box[1] >= config.get("compact_display_min_height", 24))


def compact_input_profile(shape, config):
    """Native/sharp recovery for low-resolution input; retain high-resolution baseline."""
    return (config.get("compact_display_recovery", True)
            and min(shape[:2]) <= config.get("compact_max_short_side", 400))


def preprocess_crop(crop, mode, scale, config):
    import cv2
    image = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    if mode == "color":
        return image
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    if mode == "threshold":
        gray = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
    elif mode == "bold":
        import numpy as np
        size = int(config.get("compact_bold_kernel", 2))
        gray = cv2.erode(gray, np.ones((size, size), dtype=np.uint8))
    elif mode == "sharp":
        amount = config.get("compact_sharpen_amount", 1.0)
        sigma = config.get("compact_sharpen_sigma", 1.0)
        gray = cv2.addWeighted(gray, 1 + amount, cv2.GaussianBlur(gray, (0, 0), sigma), -amount, 0)
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)


def attach_variant_unit(reading, alternative, source_scale, target_scale, minimum_iou):
    """Attach same-frame unit evidence without copying another variant's digits."""
    if reading is None or reading.get("unit") or not alternative.get("unit"):
        return reading
    from .display_locator import iou
    from .reading_parser import attach_current_unit
    ratio = target_scale / source_scale
    projected = {**alternative,
                 "number_bbox": [x * ratio for x in alternative["number_bbox"]],
                 "bbox": [x * ratio for x in alternative["bbox"]]}
    if iou(reading["number_bbox"], projected["number_bbox"]) < minimum_iou:
        return reading
    return attach_current_unit(reading, projected)


def extend_display_line(box, items):
    """Include aligned OCR fragments in the next crop, without joining their text."""
    height = box[3]-box[1]
    center = (box[1]+box[3])/2
    fragments = []
    for item in items:
        text = item.get("original_ocr_text", item["text"]).strip()
        left, top, right, bottom = item["bbox"]
        if (re.fullmatch(r"[+\-]?[0-9OIl.,]+", text) and any(ch.isdigit() for ch in text)
                and .55*height <= bottom-top <= 1.45*height
                and abs((top+bottom)/2-center) <= .35*height):
            fragments.append((max(box[0]-right, left-box[2], 0), item["bbox"]))
    for _, candidate in sorted(fragments):
        if max(box[0]-candidate[2], candidate[0]-box[2], 0) <= .65*height:
            box = box_union(box, candidate)
    return box


def color_display_unstable(frame, number_box):
    """Recognize the hollow unstable marker below a blue display header."""
    import cv2
    import numpy as np

    left, top, right, bottom = number_box
    height = bottom-top
    if height < 18:
        return False
    header = frame[max(0, int(top-.8*height)):max(0, int(top-.12*height)),
                   max(0, int(left)):min(frame.shape[1], int(right))]
    marker = frame[max(0, int(top-.12*height)):min(frame.shape[0], int(top+.65*height)),
                   max(0, int(left-2.3*height)):max(0, int(left-.15*height))]
    if not header.size or not marker.size:
        return False
    hsv = cv2.cvtColor(header, cv2.COLOR_BGR2HSV)
    if np.mean((hsv[:, :, 0] >= 90) & (hsv[:, :, 0] <= 140) & (hsv[:, :, 1] >= 80)) < .25:
        return False
    gray = cv2.cvtColor(marker, cv2.COLOR_BGR2GRAY)
    mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    contours, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is None:
        return False
    for contour, links in zip(contours, hierarchy[0]):
        if links[2] < 0:
            continue
        _, _, width, h = cv2.boundingRect(contour)
        if not (.16*height <= h <= .44*height and .7*h <= width <= 1.35*h):
            continue
        area = cv2.contourArea(contour)
        hole = cv2.contourArea(contours[links[2]])
        if area and .15 <= hole/area <= .7:
            return True
    return False
