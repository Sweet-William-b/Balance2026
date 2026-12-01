import math
from .reading_parser import box_union


def iou(a, b):
    intersection = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    area_a = max(0, a[2] - a[0]) * max(0, a[3] - a[1])
    area_b = max(0, b[2] - b[0]) * max(0, b[3] - b[1])
    return intersection / max(area_a + area_b - intersection, 1e-9)


class DisplayLocator:
    def __init__(self, config):
        self.config = config
        self.tracks = []
        self.active = None
        self.next_id = 0

    def retain_extent(self, track, candidate):
        # Text boxes can omit a narrow first/last digit or the unit. Preserve
        # the discovered screen extent while this track is alive; text is never
        # reused. Expired/new tracks start with fresh geometry.
        previous = track.get("extent")
        track["extent"] = (box_union(previous, candidate["bbox"])
                           if previous is not None and self.config.get("preserve_extent", True)
                           else candidate["bbox"].copy())

    def observe(self, candidates, timestamp, shape):
        if self.active and timestamp - self.active["last"] > self.config["lost_seconds"]:
            self.active = None
        self.tracks = [t for t in self.tracks if timestamp - t["last"] <= self.config["lost_seconds"]]
        used = set()
        for candidate in candidates:
            available = [t for t in self.tracks if t["id"] not in used and
                         iou(t["bbox"], candidate["number_bbox"]) >= self.config["association_iou"]]
            if available:
                track = max(available, key=lambda t: iou(t["bbox"], candidate["number_bbox"]))
                if track["value"] != candidate["value"]:
                    track["changes"] += 1
                track["bbox"] = [.7*a + .3*b for a, b in zip(track["bbox"], candidate["number_bbox"])]
            else:
                track = {"id": self.next_id, "bbox": candidate["number_bbox"].copy(),
                         "hits": 0, "changes": 0, "unit_hits": 0, "first": timestamp}
                self.next_id += 1
                self.tracks.append(track)
            used.add(track["id"])
            track.update(last=timestamp, value=candidate["value"])
            track["hits"] += 1
            track["unit_hits"] += bool(candidate["unit"])
            self.retain_extent(track, candidate)
            track["candidate"] = candidate
        eligible = [t for t in self.tracks if t["hits"] >= self.config["min_hits"] and
                    timestamp - t["last"] <= 1.5]
        if self.config.get("require_display_evidence", False):
            eligible = [t for t in eligible if t["unit_hits"] or t["changes"]]
        def score(t):
            b = t["bbox"]
            return math.log1p((b[2]-b[0])*(b[3]-b[1])) + min(t["hits"], 10 if t["unit_hits"] else self.config.get("unitless_hit_cap", 3)) + min(t["changes"], 5) + min(t["unit_hits"], 5)
        if eligible:
            best = max(eligible, key=score)
            # Repetition alone must not lock onto a printed decimal label.
            # Keep normal hysteresis once any explicit unit supported the track.
            margin = self.config["switch_margin"] if self.active and self.active["unit_hits"] else 0
            if self.active is None or (best is not self.active and score(best) > score(self.active) + margin):
                self.active = best
        return self.roi(shape)

    def track_reading(self, candidate, timestamp):
        """Local numeric evidence can keep a discovered ROI alive."""
        if self.active is None:
            return False
        if iou(self.active["bbox"], candidate["number_bbox"]) < self.config["association_iou"]:
            return False
        self.active["last"] = timestamp
        if candidate.get("unit") and (self.config.get("require_display_evidence", False)
                                      or candidate.get("unit_recognition_source") == "current_frame_decimal_retry"):
            # A unit re-read alongside these digits supports this track even
            # when the full-frame detector only saw a unitless integer.
            self.active["unit_hits"] = max(self.active["unit_hits"], 1)
        self.active["bbox"] = [.7*a + .3*b for a, b in zip(self.active["bbox"], candidate["number_bbox"])]
        self.retain_extent(self.active, candidate)
        return True

    def roi(self, shape):
        if self.active is None:
            return None
        b = box_union(self.active["bbox"], self.active["extent"])
        w, h = b[2]-b[0], b[3]-b[1]
        # Include a nearby unit without assuming a particular screen or camera position.
        return [max(0, int(b[0] - .25*w)), max(0, int(b[1] - .4*h)),
                min(shape[1], int(b[2] + self.config["right_padding"]*w)),
                min(shape[0], int(b[3] + .4*h))]
