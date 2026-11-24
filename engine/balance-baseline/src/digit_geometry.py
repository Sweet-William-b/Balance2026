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


def decimal_retry_crops(frame, roi, scale, number_bbox, polygon, digit_count):
    """Prepare independent current-pixel views only for an isolated dot between digits."""
    box = np.asarray(number_bbox) / scale + np.tile(roi[:2], 2)
    if polygon is not None:
        points = np.asarray(polygon, dtype=np.float32) / scale + np.float32(roi[:2])
        across = points[1] - points[0]
        if across[0] > 0 and abs(across[1]) > .05 * across[0]:
            width = round(float(np.linalg.norm(across)))
            height = round(float(np.linalg.norm(points[3] - points[0])))
            if width < 2 or height < 12:
                return None
            x, y = round(.2 * height), round(.35 * height)
            target = np.float32([[x, y], [x + width, y], [x + width, y + height], [x, y + height]])
            size = (x + round(1.65 * width), y + round(1.4 * height))
            corners = np.float32([[[0, 0], [size[0]-1, 0], [size[0]-1, size[1]-1], [0, size[1]-1]]])
            source = cv2.perspectiveTransform(corners, cv2.getPerspectiveTransform(target, points))
            if np.any(source < 0) or np.any(source >= [frame.shape[1], frame.shape[0]]):
                return None
            frame = cv2.warpPerspective(frame, cv2.getPerspectiveTransform(points, target), size)
            box = np.array([x, y, x + width, y + height])
    x, y, right, bottom = box.astype(int)
    height, width = bottom - y, right - x
    if height < 12 or width <= 0:
        return None
    left = max(0, x - 2)
    top = max(0, y - round(.20 * height))
    crop = frame[top:bottom + round(.26 * height), left:right + 2]
    joint = frame[max(0, y - round(.12 * height)):bottom + round(.12 * height) + 1,
                  max(0, x - round(.05 * height)):right + round(.45 * width) + 1]
    if crop.size == 0 or joint.size == 0:
        return None
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))
    ink = cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, kernel)
    strength = np.percentile(ink, 99)
    if strength <= 0:
        return None
    body = ink[round(.24 * height):round(.84 * height)].max(axis=0)
    gaps = body < .25 * strength
    edges = np.flatnonzero(np.diff(np.r_[False, ~gaps, False]))
    if len(edges) != 2 * digit_count:
        return None
    # A visible lower stroke must distinguish the proposed decimal gap
    # from ordinary spaces between digits. Do not draw or insert a dot.
    # Both principal curvatures are positive in a dark dot. An adjacent
    # vertical stroke can be equally dark but curves along just one axis.
    smooth = cv2.GaussianBlur(gray.astype(np.float32), (3, 3), .8)
    xx = cv2.Sobel(smooth, -1, 2, 0)
    yy = cv2.Sobel(smooth, -1, 0, 2)
    xy = cv2.Sobel(smooth, -1, 1, 1)
    blob = (xx + yy - np.hypot(xx - yy, 2 * xy)) / 2
    baseline = blob[max(0, bottom - top - round(.22 * height)):bottom - top + 2]
    if not baseline.size:
        return None
    scores = [float(baseline[:, a:b].max()) for a, b in zip(edges[1:-2:2], edges[2::2])]
    if len(scores) < 2:
        return None
    best, runner_up = sorted(scores, reverse=True)[:2]
    if best < .08 * strength or best <= 1.5 * runner_up:
        return None
    enhanced = 255 - np.uint8(np.clip(ink * (1.0 + 2.0 * gaps) * 2.8, 0, 255))
    # Strengthen existing dark strokes in the second view.
    thickened = cv2.erode(enhanced, np.ones((2, 2), np.uint8))
    return enhanced, thickened, joint, scores


def lcd_decimal_position(image, box, digits):
    """Locate a separated LCD dot between the same number of observed digit bodies."""
    x, y, right, bottom = map(round, box)
    height = bottom-y
    if height < 28 or right-x < height:
        return None
    left, top = max(0, x-2), max(0, y-2)
    patch = image[top:bottom+round(.08*height), left:right+2]
    if not patch.size:
        return None
    gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
    if np.median(gray) < 90:
        gray = 255-gray
    blur = cv2.GaussianBlur(gray, (3, 3), 0)
    mask = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY_INV+cv2.THRESH_OTSU)[1]
    _, _, stats, centers = cv2.connectedComponentsWithStats(mask)
    dots = [cx for (_, _, w, h, area), (cx, cy) in zip(stats[1:], centers[1:])
            if (.025*height <= w <= .16*height and .025*height <= h <= .16*height
                and .70*height <= cy <= 1.05*height and .55 <= w/h <= 1.6
                and area >= .43*w*h and .12*height <= cx <= gray.shape[1]-.12*height)]
    if len(dots) != 1:
        return None
    # Use the middle of the digits to count the bodies. Independently use the
    # connected component near the baseline to distinguish the dot from strokes.
    ink = cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT,
                           cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15)))
    strength = np.percentile(ink, 99)
    if not strength:
        return None
    dot = dots[0]
    offset = y-top
    for lower, upper, threshold in ((.04, .64, .25), (.12, .68, .25), (.22, .72, .27)):
        band = ink[offset+round(lower*height):offset+round(upper*height)]
        if not band.size:
            return None
        strokes = band.max(axis=0) >= threshold*strength
        edges = np.flatnonzero(np.diff(np.r_[False, strokes, False]))
        if len(edges) != 2*digits:
            continue
        matches = [i for i, (a, b) in enumerate(zip(edges[1:-2:2], edges[2::2]), 1)
                   if a-.05*height <= dot <= b+.05*height]
        if len(matches) == 1:
            return matches[0]
    return None
