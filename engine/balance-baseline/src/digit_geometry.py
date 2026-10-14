"""Find adjacent tall LCD strokes omitted by a numeric text detector."""
import cv2
import numpy as np


def complete_numeric_polygon(image, polygon, config):
    polygon = np.asarray(polygon, dtype=float)
    x1, y1 = map(float, polygon.min(axis=0))
    x2, y2 = map(float, polygon.max(axis=0))
    height = y2 - y1
    if height < 12 or not config.get("numeric_edge_check", True):
        return None
    padding = config.get("numeric_edge_search_heights", .8) * height
    left, top = max(0, int(x1-padding)), max(0, int(y1-.15*height))
    right = min(image.shape[1], int(np.ceil(x2+padding)))
    bottom = min(image.shape[0], int(np.ceil(y2+.15*height)))
    patch = image[top:bottom, left:right]
    if patch.size == 0:
        return None
    gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY) if patch.ndim == 3 else patch
    mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    kernel = np.ones((max(3, round(.1*height)) | 1, 1), np.uint8)
    closed = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    _, _, stats, _ = cv2.connectedComponentsWithStats(closed)
    glyphs = []
    for component in stats[1:]:
        # OpenCV returns np.intc. Evidence is written into JSON by both
        # entry points, so convert at the source before any arithmetic.
        x, y, width, h, area = map(int, component)
        # Units, plus/minus signs and decimal points are shorter than digits.
        # Reject border strokes touching the search area's vertical edges.
        if (config.get("numeric_edge_min_height_ratio", .5)*height <= h <= 1.25*height
                and width < .95*height and area >= 1.5*h
                and y > 0 and y+h < patch.shape[0]
                and abs(top+y+h/2-(y1+y2)/2) <= .3*height):
            glyphs.append([left+x, top+y, left+x+width, top+y+h])
    extra = [b for b in glyphs if b[2] <= x1 or b[0] >= x2]
    if not extra:
        return None
    bounds = [x1, y1, x2, y2]
    included = []
    for b in sorted(extra, key=lambda b: min(abs(b[2]-x1), abs(b[0]-x2))):
        gap = max(bounds[0]-b[2], b[0]-bounds[2], 0)
        if gap <= config.get("numeric_edge_max_gap_heights", .65)*height:
            bounds = [min(bounds[0], b[0]), min(bounds[1], b[1]),
                      max(bounds[2], b[2]), max(bounds[3], b[3])]
            included.append(b)
    if not included:
        return None
    margin = config.get("numeric_edge_crop_padding_heights", .06)*height
    a, b = max(0, bounds[0]-margin), max(0, bounds[1]-margin)
    c = min(image.shape[1]-1, bounds[2]+margin)
    d = min(image.shape[0]-1, bounds[3]+margin)
    return {"polygon": [[float(a), float(b)], [float(c), float(b)],
                        [float(c), float(d)], [float(a), float(d)]],
            "extra_digit_boxes": [[int(value) for value in box] for box in included],
            "extra_digit_count": len(included)}
