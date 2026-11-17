"""Geometry/preprocessing policy; never derives a displayed numerical value."""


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
