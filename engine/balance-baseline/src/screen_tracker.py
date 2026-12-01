"""Experimental translation tracking for locally detected display text."""
import cv2
import numpy as np


class ScreenTracker:
    def __init__(self, minimum_correlation=.88):
        self.minimum_correlation = minimum_correlation
        self.track_id = None
        self.template = None
        self.box = None

    def remember(self, frame, regions, track_id):
        boxes = [region["polygon"] for region in regions if region["numeric"]]
        if not boxes:
            if self.track_id != track_id:
                self.track_id = None
            return
        points = np.asarray(boxes).reshape(-1, 2)
        x, y = np.floor(points.min(axis=0)).astype(int)
        right, bottom = np.ceil(points.max(axis=0)).astype(int)
        height = bottom - y
        margin = max(2, height // 4)
        left, top = max(0, x - margin), max(0, y - margin)
        right, bottom = min(frame.shape[1], right + margin), min(frame.shape[0], bottom + margin)
        fixed_top = max(0, y - max(12, height // 2))
        header = frame[fixed_top:y, left:right]
        if header.shape[0] >= 8 and header.shape[1] >= 16:
            gray_header = cv2.cvtColor(header, cv2.COLOR_BGR2GRAY)
            if gray_header.std() >= 12:
                self.template, self.box, self.track_id = gray_header, (left, fixed_top, right, y), track_id
                return
        crop = frame[top:bottom, left:right]
        if crop.shape[0] < 8 or crop.shape[1] < 16:
            return
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        if gray.std() < 8:
            return
        self.template, self.box, self.track_id = gray, (left, top, right, bottom), track_id

    def shift(self, frame, track_id):
        if self.template is None or self.track_id != track_id:
            return None
        left, top, right, bottom = self.box
        margin = max(8, min(32, (bottom - top) // 2))
        x, y = max(0, left - margin), max(0, top - margin)
        crop = frame[y:min(frame.shape[0], bottom + margin), x:min(frame.shape[1], right + margin)]
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        scores = cv2.matchTemplate(gray, self.template, cv2.TM_CCOEFF_NORMED)
        _, quality, _, (dx, dy) = cv2.minMaxLoc(scores)
        if quality < self.minimum_correlation:
            return None
        return (x + dx - left, y + dy - top)
