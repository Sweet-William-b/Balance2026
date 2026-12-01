"""Current-pixel readers and stability cues for known display layouts."""
from dataclasses import dataclass

import cv2
import numpy as np

from .reading_parser import parse_reading


# Top, middle, bottom, upper left/right, lower left/right.
SEGMENTS = {
    (1, 0, 1, 1, 1, 1, 1): "0",
    (1, 1, 1, 0, 1, 1, 0): "2",
    (1, 1, 1, 0, 1, 0, 1): "3",
    (0, 1, 0, 1, 1, 0, 1): "4",
    (1, 1, 1, 1, 0, 0, 1): "5",
    (1, 1, 1, 1, 0, 1, 1): "6",
    (1, 0, 0, 0, 1, 0, 1): "7",
    (1, 1, 1, 1, 1, 1, 1): "8",
    (1, 1, 1, 1, 1, 0, 1): "9",
}


def runs(mask):
    edges = np.flatnonzero(np.diff(np.r_[False, mask, False]))
    return list(zip(edges[::2], edges[1::2]))


def seven_segment(glyph, height):
    """Read the presence of individual strokes, rejecting unknown combinations."""
    if glyph.shape[1] < .29*height:
        return "1" if glyph[:glyph.shape[0]//2].mean() > .13 and glyph[glyph.shape[0]//2:].mean() > .13 else None
    standard = cv2.resize(glyph.astype(np.uint8), (36, 60), interpolation=cv2.INTER_NEAREST)
    horizontal = [int(standard[a:b, 8:28].mean(axis=1).max() > .55)
                  for a, b in ((0, 13), (25, 38), (47, 60))]
    vertical = [int(standard[y1:y2, x1:x2].mean() > .20)
                for y1, y2 in ((12, 25), (38, 49)) for x1, x2 in ((0, 13), (23, 36))]
    return SEGMENTS.get(tuple(horizontal + vertical))


@dataclass
class ScreenSample:
    profile: str
    box: list
    unit_state: str = "unknown"
    reading: dict | None = None
    sign_indicator: str | None = None
    unstable_marker: bool = False
    crop: np.ndarray | None = None


class ScreenProfiles:
    def __init__(self):
        self.quad = None
        self.box = None
        self.color_box = None
        self.black_quad = None
        self.next_probe = 0.0
        self.blank_count = 0
        self.serial = 0

    def sample(self, frame, timestamp, read_digits=True, track_gray_digits=False):
        cached = None
        if self.quad is not None:
            cached = self.lcd_sample(frame, self.quad, locked=True, read_digits=read_digits or track_gray_digits)
            if cached is not None and (not read_digits or cached.unit_state == "absent" or cached.reading):
                return self.confirm_blank(cached)
        if self.color_box is not None:
            color = color_readout(frame, self.color_box)
            if color is not None:
                return color
        if self.black_quad is not None:
            black = black_readout(frame, self.black_quad)
            if black is not None:
                return black
        if timestamp < self.next_probe:
            return self.confirm_blank(cached) if cached is not None else None
        self.next_probe = timestamp + (.25 if cached is not None else .65)
        for quad in lcd_quads(frame, self.box, nearby_only=cached is not None):
            box = quad_box(quad)
            same_screen = self.box is not None and overlapping_screen(self.box, box)
            if cached is not None and not same_screen:
                continue
            reading = self.lcd_sample(frame, quad, locked=same_screen, read_digits=True)
            if reading is not None and reading.reading is not None:
                if not same_screen:
                    self.serial += 1
                    self.blank_count = 0
                self.quad, self.box = quad, reading.box
                self.color_box = None
                self.black_quad = None
                return self.confirm_blank(reading)
        if cached is not None:
            return self.confirm_blank(cached)
        self.quad = None
        self.blank_count = 0
        color_box = find_color_header(frame)
        if color_box is not None and (self.color_box is None or not overlapping_screen(self.color_box, color_box)):
            self.serial += 1
        self.color_box = color_box
        if self.color_box is not None:
            self.black_quad = None
            return color_readout(frame, self.color_box)
        for quad in black_quads(frame):
            black = black_readout(frame, quad)
            if black is not None:
                if self.black_quad is None or not overlapping_screen(quad_box(self.black_quad), black.box):
                    self.serial += 1
                self.black_quad = quad
                return black
        self.black_quad = None
        return None

    def confirm_blank(self, sample):
        self.blank_count = self.blank_count + 1 if sample.unit_state == "absent" else 0
        if sample.unit_state == "absent" and self.blank_count < 2:
            sample.unit_state = "unknown"
        return sample

    def lcd_sample(self, frame, quad, locked, read_digits):
        screen = rectify(frame, quad)
        if screen is None:
            return None
        reading = read_lcd(screen, locked=locked, read_digits=read_digits)
        if reading is None:
            return None
        box = quad_box(quad)
        if locked and read_digits and reading[0] == "visible" and reading[1] is None:
            left, top, right, bottom = box
            axis = np.float32([[left, top], [right, top], [right, bottom], [left, bottom]])
            # Small tilt from a cached bezel can fuse a dot with a neighboring stroke.
            offset = np.max(np.min(np.linalg.norm(quad[:, None, :] - axis[None, :, :], axis=2), axis=1))
            if .5 <= offset <= .12*(bottom-top):
                alternative = rectify(frame, axis)
                if alternative is not None:
                    recovered = read_lcd(alternative, locked=True)
                    gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
                    original_unit, _ = unit_from_lcd(gray < np.median(gray[8:150, 36:765])-37)
                    if (original_unit and recovered and recovered[1]
                            and recovered[1]["unit"] == original_unit):
                        reading = recovered
        return ScreenSample("gray_lcd", box, *reading)


def quad_box(quad):
    return [*map(int, quad.min(axis=0)), *map(int, quad.max(axis=0))]


def overlapping_screen(a, b):
    from .display_locator import iou
    return iou(a, b) >= .65


def lcd_quads(frame, prior_box, nearby_only=False):
    """Discover the LCD bezel from the image, independently of OCR digits."""
    h, w = frame.shape[:2]
    areas = []
    if prior_box is not None:
        l, t, r, b = prior_box
        pad = max(20, (b-t)//2)
        areas.append((max(0, l-pad), max(0, t-pad), min(w, r+pad), min(h, b+pad)))
    if not nearby_only:
        areas.append((0, 0, w, h))
    for l, t, r, b in areas:
        gray = cv2.cvtColor(frame[t:b, l:r], cv2.COLOR_BGR2GRAY)
        mask = cv2.Canny(gray, 45, 135)
        contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:32]:
            _, _, width, height = cv2.boundingRect(contour)
            if not (width >= .30*w and height >= 52 and 2.6 < width/height < 6.5):
                continue
            quad = cv2.approxPolyDP(contour, .014*cv2.arcLength(contour, True), True)
            if len(quad) == 4 and cv2.isContourConvex(quad):
                yield quad.reshape(4, 2).astype(np.float32) + np.float32([l, t])


def rectify(frame, quad):
    order = quad[np.argsort(quad[:, 0])]
    left, right = order[:2], order[2:]
    left, right = left[np.argsort(left[:, 1])], right[np.argsort(right[:, 1])]
    source = np.float32([left[0], right[0], right[1], left[1]])
    width, height = np.linalg.norm(right[0]-left[0]), np.linalg.norm(left[1]-left[0])
    if width < 2.6*height or height < 50:
        return None
    target = np.float32([[0, 0], [799, 0], [799, 179], [0, 179]])
    # Warp only the small screen patch to keep this branch cheaper than detection.
    return cv2.warpPerspective(frame, cv2.getPerspectiveTransform(source, target), (800, 180))


def lcd_digit_ink(ink, left, right):
    patch = ink[3:117, max(53, left-4):min(638, right+5)]
    # Remove the bezel without dropping disconnected seven-segment strokes.
    bezel = ink[3:117, 53:638].mean(axis=1) > .7
    patch = patch & ~bezel[:, None]
    _, labels, boxes, _ = cv2.connectedComponentsWithStats(patch.astype(np.uint8))
    kept = ((boxes[:, 4] >= 45) & (boxes[:, 3] >= 8)
            & ~((boxes[:, 1] <= 2) & (boxes[:, 3] <= 12)))
    kept[0] = False
    return kept[labels]


def lcd_gap_points(gray, background, positions):
    points = []
    for i, (a, b) in enumerate(zip(positions, positions[1:]), 1):
        left, right = a[1]+1, b[0]-2
        if right-left < 7:
            continue
        # Isolate the inter-digit space before labeling: a real dot can
        # touch the preceding digit at low source resolutions.
        mask = gray[78:113, left:right] < background-52
        _, _, boxes, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
        if any(5 <= w <= 14 and 5 <= h <= 14 and 7 <= y <= 26
               and area >= .6*w*h and x+w < mask.shape[1]
               for x, y, w, h, area in boxes[1:]):
            points.append(i)
    return points


def read_lcd(screen, locked=False, read_digits=True):
    """Parse aligned seven-segment strokes and the physically visible unit."""
    gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
    if not locked:
        hsv = cv2.cvtColor(screen[8:132, 35:765], cv2.COLOR_BGR2HSV)
        if np.mean(hsv[:, :, 1] > 95) > .12:
            return None
    background = float(np.median(gray[8:150, 36:765]))
    if not 105 <= background <= 220:
        return None
    rim = gray[70:150, :8], gray[70:150, -8:]
    if any(np.count_nonzero(strip < background-23) < .38*strip.size for strip in rim):
        return None
    ink = gray < background-37
    unit, unit_state = unit_from_lcd(ink)
    if locked and not read_digits:
        return unit_state, None, None
    failed_read = (unit_state, None, None) if locked else None
    body = ink[9:71, 53:638]
    groups = [(a+53, b+53) for a, b in runs(body.sum(axis=0) >= 6) if b-a >= 6]
    if not 1 <= len(groups) <= 10:
        return failed_read
    number, positions = [], []
    for left, right in groups:
        if right-left > 79 or (positions and left-positions[-1][1] > 82):
            return failed_read
        patch = ink[3:107, max(53, left-4):min(638, right+5)]
        ys, xs = np.where(patch)
        digit = None
        if len(ys) and 66 <= ys.max()-ys.min() <= 102:
            glyph = patch[ys.min():ys.max()+1, xs.min():xs.max()+1]
            digit = seven_segment(glyph, len(glyph))
        if digit is None:
            patch = lcd_digit_ink(ink, left, right)
            ys, xs = np.where(patch)
            if len(ys) and 66 <= ys.max()-ys.min() <= 108:
                glyph = patch[ys.min():ys.max()+1, xs.min():xs.max()+1]
                digit = seven_segment(glyph, len(glyph))
        if digit is None:
            return failed_read
        number.append(digit)
        positions.append((left, right))

    # Dot candidates are detached, small round components below the digit bodies.
    dot_mask = gray[74:115, 53:638] < background-52
    _, _, boxes, centers = cv2.connectedComponentsWithStats(dot_mask.astype(np.uint8))
    point_positions = []
    for (_, y, w, h, area), (cx, _) in zip(boxes[1:], centers[1:]):
        if 4 <= w <= 13 and 4 <= h <= 13 and 10 <= y <= 33 and area >= .45*w*h:
            point_positions.extend(i for i, (a, b) in enumerate(zip(positions, positions[1:]), 1)
                                   if a[1]-4 <= cx+53 <= b[0]+5)
    if not point_positions and unit_state == "visible":
        point_positions = lcd_gap_points(gray, background, positions)
    if len(point_positions) > 1:
        return failed_read
    if point_positions:
        number.insert(point_positions[0], ".")

    sign_area = ink[30:83, 14:55]
    sign = None
    if sign_area.sum() >= 28:
        horizontal = sign_area.sum(axis=1).max() >= 13
        vertical = sign_area.sum(axis=0).max() >= 14
        sign = "+" if horizontal and vertical else "-" if horizontal else None
    if not point_positions:
        return unit_state, None, sign
    text = ("-" if sign == "-" else "") + "".join(number)
    parsed = parse_reading(text, unit)
    if parsed:
        parsed.update(confidence=.97, unit_recognition_source="lcd_current_pixels")
    return unit_state, parsed, sign


def unit_from_lcd(ink):
    unit = ink[47:129, 638:766]
    _, _, boxes, _ = cv2.connectedComponentsWithStats(unit.astype(np.uint8))
    glyphs = sorted((x, y, w, h) for x, y, w, h, area in boxes[1:]
                    if 12 <= w <= 49 and 29 <= h <= 61 and area >= 1.4*h)
    if len(glyphs) == 2 and glyphs[1][3] >= glyphs[0][3]+4:
        return "mg", "visible"
    if len(glyphs) == 1:
        _, _, w, h = glyphs[0]
        if h > 1.25*w:
            return "g", "visible"
    if glyphs:
        return None, "visible"
    return None, "absent" if unit.sum() < 24 else "unknown"


def blue_pixels(image):
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    return cv2.inRange(hsv, (90, 85, 45), (140, 255, 255))


def find_color_header(frame):
    h, w = frame.shape[:2]
    reduced = cv2.resize(frame, (w//2, h//2), interpolation=cv2.INTER_AREA)
    mask = blue_pixels(reduced)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:12]:
        x, y, width, height = (2*v for v in cv2.boundingRect(contour))
        if width >= .38*w and 4.5 < width/max(height, 1) < 15:
            box = [x, y, x+width, y+height]
            if color_readout(frame, box) is not None:
                return box
    return None


def color_readout(frame, header):
    x, y, right, bottom = header
    width, height = right-x, bottom-y
    header_image = frame[y:bottom, x:right]
    if not header_image.size or np.count_nonzero(blue_pixels(header_image)) < .37*width*height:
        return None
    left = max(0, x-round(.16*width))
    row_bottom = min(frame.shape[0], bottom+round(1.65*height))
    limit = min(frame.shape[1], right+round(.40*width))
    strip = frame[bottom:row_bottom, left:limit]
    if not strip.size:
        return None
    gray_strip = cv2.cvtColor(strip, cv2.COLOR_BGR2GRAY)
    light = (gray_strip[::max(1, height//20)] > 125).mean(axis=0) >= .40
    search = max(0, right-left-round(.12*width))
    edges = [a for a, b in runs(~light) if a >= search and b-a >= max(3, round(.012*width))]
    right = max(right, left+edges[0] if edges else limit)
    row = frame[bottom:row_bottom, left:right]
    if not row.size or np.median(cv2.cvtColor(row, cv2.COLOR_BGR2GRAY)) < 115:
        return None
    marker = row[:round(.83*height), :round(.24*width)]
    gray = cv2.cvtColor(marker, cv2.COLOR_BGR2GRAY)
    mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    contours, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    unstable = False
    if hierarchy is not None:
        for contour, links in zip(contours, hierarchy[0]):
            _, _, w, h = cv2.boundingRect(contour)
            if links[2] < 0 or not (.14*height <= h <= .42*height and .65*h <= w <= 1.45*h):
                continue
            area = cv2.contourArea(contour)
            if area and .13 <= cv2.contourArea(contours[links[2]])/area <= .78:
                unstable = True
                break
    return ScreenSample("color_touchscreen", [left, bottom, right, row_bottom], unstable_marker=unstable)


def black_quads(frame):
    h, w = frame.shape[:2]
    gray = cv2.cvtColor(cv2.resize(frame, (w//2, h//2)), cv2.COLOR_BGR2GRAY)
    mask = cv2.morphologyEx((gray < 110).astype(np.uint8), cv2.MORPH_CLOSE,
                            np.ones((3, 5), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:35]:
        _, _, width, height = cv2.boundingRect(contour)
        if width < .22*w or height < 14 or not 2.6 < width/height < 8.5:
            continue
        poly = cv2.approxPolyDP(contour, .021*cv2.arcLength(contour, True), True)
        if len(poly) == 4 and cv2.isContourConvex(poly):
            yield 2*poly.reshape(4, 2)


def black_readout(frame, quad):
    screen = rectify(frame, quad)
    if screen is None:
        return None
    gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
    body = gray[32:160, 20:767]
    background = float(np.median(body))
    if background > 112:
        return None
    bright = body > max(130, background+50)
    body_ink = bright[:, 110:570]
    if not .045 < body_ink.mean() < .47 or np.count_nonzero(body_ink.mean(axis=0) > .28) < 75:
        return None
    crop = cv2.cvtColor(255-body, cv2.COLOR_GRAY2BGR)
    unit_state = "absent" if bright[68:, 612:].mean() < .007 else "unknown"
    return ScreenSample("black_bright", quad_box(quad), unit_state=unit_state, crop=crop)
