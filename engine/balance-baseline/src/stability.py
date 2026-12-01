from collections import deque
from decimal import Decimal
import math
import numpy as np


class StabilityDetector:
    def __init__(self, config, sample_fps):
        self.config = config
        self.sample_fps = sample_fps
        self.window = deque()
        self.current = None
        self.segments = []
        self.last_valid = None

    def reset(self):
        self.window.clear()
        self.current = None
        self.last_valid = None

    @staticmethod
    def display_key(row):
        # Include trailing zeros and the displayed unit in the reading's identity.
        text = row.get("display_value")
        value = text if text is not None else Decimal(str(row["value_g"]))
        return row["unit"], value, row.get("display_decimal_places"), row["resolution_g"]

    def longest_display_in_window(self, mask, start, end):
        """Estimate display duration using existing samples, without extra OCR.

        A sample represents the interval up to the next sample. Clip that
        interval to the rolling window; intervals touching an outlier do not
        vote. Keep the latest real sample for each exact display identity.
        """
        samples = list(self.window)
        candidates = {}
        for index, (sample, valid) in enumerate(zip(samples, mask)):
            if not valid:
                continue
            key = self.display_key(sample)
            entry = candidates.setdefault(key, {"seconds": 0.0, "source": sample})
            entry["source"] = sample
            if index + 1 < len(samples) and mask[index + 1]:
                left = max(start, sample["timestamp"])
                right = min(end, samples[index + 1]["timestamp"])
                entry["seconds"] += max(0.0, right - left)
        longest = max(entry["seconds"] for entry in candidates.values())
        # Treat numerical round-off as a tie, then prefer the latest observation.
        chosen = max((entry for entry in candidates.values()
                      if longest - entry["seconds"] <= 1e-9),
                     key=lambda entry: entry["source"]["timestamp"])
        return chosen["source"], chosen["seconds"], sum(
            entry["seconds"] for entry in candidates.values())

    def observe_identical(self, row):
        """Confirm only after one observed display persists for the whole interval."""
        cfg, t = self.config, row["timestamp"]
        if row["value_g"] is None:
            # Missing OCR is not evidence that the display stayed unchanged.
            row["stability_reset_reason"] = (row.get("reading_issue") or
                                             ("unit_missing" if row.get("display_value") is not None else "reading_missing"))
            self.reset()
            return
        gap = self.last_valid is not None and t - self.last_valid > cfg["max_gap_seconds"]
        changed = bool(self.window) and self.display_key(self.window[-1]) != self.display_key(row)
        if gap or changed:
            if gap:
                row["stability_reset_reason"] = "sample_gap"
            elif self.window[-1]["unit"] != row["unit"]:
                row["stability_reset_reason"] = "display_unit_changed"
            elif self.window[-1].get("display_decimal_places") != row.get("display_decimal_places"):
                row["stability_reset_reason"] = "display_precision_changed"
            else:
                row["stability_reset_reason"] = "display_value_changed"
            self.reset()
        self.last_valid = t
        self.window.append(row)
        row["inlier"] = True
        if self.current is None:
            duration = max(cfg["window_seconds"], cfg["stable_seconds"])
            required = math.ceil(duration * self.sample_fps * cfg["min_valid_ratio"])
            if len(self.window) < required or t - self.window[0]["timestamp"] < duration - 1e-6:
                return
            self.current = {
                "start": self.window[0]["timestamp"], "confirmed_at": t, "end": t,
                "value_g": row["value_g"], "unit": row["unit"],
                "display_value": row.get("display_value"),
                "display_decimal_places": row.get("display_decimal_places"),
                "display_reading_timestamp": t,
                "display_raw_ocr": row.get("raw_ocr"),
                "display_unit_source": row.get("unit_source"),
                "display_corrected_ocr": row.get("corrected_ocr"),
                "value_source": "identical_display_for_stable_duration",
                "confidence": float(np.mean([sample["confidence"] for sample in self.window])),
                "resolution_g": row["resolution_g"],
            }
            self.segments.append(self.current)
        self.current["end"] = t
        row.update(stable=True, stable_value_g=self.current["value_g"],
                   stable_display_value=self.current["display_value"])

    def observe(self, row):
        cfg, t = self.config, row["timestamp"]
        row.update(stable=False, stable_value_g=None, stable_display_value=None, inlier=False,
                   stability_reset_reason=None)
        if row.get("reading_issue") == "display_unstable_marker":
            row["stability_reset_reason"] = row["reading_issue"]
            self.reset()
            return
        if cfg.get("require_identical_display", False):
            self.observe_identical(row)
            return
        if row["value_g"] is None:
            row["stability_reset_reason"] = (row.get("reading_issue") or
                                             ("unit_missing" if row.get("display_value") is not None else "reading_missing"))
            self.reset()
            return
        if self.last_valid is not None and t - self.last_valid > cfg["max_gap_seconds"]:
            row["stability_reset_reason"] = "sample_gap"
            self.reset()
        if self.window and self.window[-1]["unit"] != row["unit"]:
            row["stability_reset_reason"] = "display_unit_changed"
            self.reset()
        self.last_valid = t
        self.window.append(row)
        duration = max(cfg["window_seconds"], cfg["stable_seconds"])
        # Retain the sample immediately before the boundary for noninteger video FPS.
        while len(self.window) > 1 and t - self.window[1]["timestamp"] >= duration - 1e-6:
            self.window.popleft()
        required = math.ceil(duration * self.sample_fps * cfg["min_valid_ratio"])
        if len(self.window) < required or t - self.window[0]["timestamp"] < duration - 1e-6:
            return
        values = np.array([r["value_g"] for r in self.window])
        median = float(np.median(values))
        resolution = float(np.median([r["resolution_g"] for r in self.window]))
        tolerance = max(cfg["threshold_g"], cfg["max_digit_fluctuation"] * resolution)
        mad = float(np.median(np.abs(values - median)))
        mask = np.abs(values - median) <= max(cfg["mad_multiplier"] * 1.4826 * mad, tolerance)
        inliers = values[mask]
        spread = float(np.ptp(inliers)) if len(inliers) else float("inf")
        row["inlier"] = bool(mask[-1])
        good = float(mask.mean()) >= 1 - cfg["max_outlier_ratio"] and spread <= tolerance + 1e-12
        if not good:
            row["stability_reset_reason"] = "display_fluctuation_exceeds_tolerance"
            self.current = None
            return
        accepted = [r for r, valid in zip(self.window, mask) if valid]
        if (any(r.get("unit_source") == "confirmed_fixed_range" for r in accepted)
                and sum(r.get("unit_source") not in ("confirmed_fixed_range", "recent_same_roi", "unknown", None)
                        for r in accepted) < cfg.get("range_min_current_unit_samples", 2)):
            row["stability_reset_reason"] = "current_unit_evidence_insufficient"
            self.current = None
            return
        center = float(np.median(inliers))
        if self.current is not None and abs(self.current["stability_anchor_g"] - center) > tolerance + 1e-12:
            row["stability_reset_reason"] = "display_drift_exceeds_tolerance"
            self.current = None
        if not mask[-1]:
            return
        source, display_seconds, valid_seconds = self.longest_display_in_window(mask, t - duration, t)
        if self.current is None:
            if t - accepted[0]["timestamp"] < cfg["stable_seconds"] - 1e-6:
                return
            self.current = {"start": accepted[0]["timestamp"], "confirmed_at": t,
                            "end": t, "value_g": source["value_g"], "unit": source["unit"],
                            "display_value": source.get("display_value"),
                            "display_decimal_places": source.get("display_decimal_places"),
                            "display_reading_timestamp": source["timestamp"],
                            "display_raw_ocr": source.get("raw_ocr"),
                            "display_unit_source": source.get("unit_source"),
                            "display_corrected_ocr": source.get("corrected_ocr"),
                            "value_source": "observed_display_longest_duration_in_window",
                            "stability_mode": "small_display_fluctuations",
                            "stability_anchor_g": center,
                            "tolerance_g": tolerance, "max_observed_spread_g": spread,
                            "confidence": float(np.mean([r["confidence"] for r in accepted])),
                            "resolution_g": source["resolution_g"]}
            self.segments.append(self.current)
        self.current["end"] = t
        self.current["max_observed_spread_g"] = max(self.current["max_observed_spread_g"], spread)
        # Update the representative as the window moves, preserving a real reading.
        # The drift anchor stays fixed so selection cannot hide gradual drift.
        self.current.update(value_g=source["value_g"], unit=source["unit"],
                            display_value=source.get("display_value"),
                            display_decimal_places=source.get("display_decimal_places"),
                            display_reading_timestamp=source["timestamp"],
                            display_raw_ocr=source.get("raw_ocr"),
                            display_unit_source=source.get("unit_source"),
                            display_corrected_ocr=source.get("corrected_ocr"),
                            resolution_g=source["resolution_g"],
                            display_selection_window_start=t - duration,
                            display_selection_window_end=t,
                            display_duration_seconds=display_seconds,
                            display_valid_duration_seconds=valid_seconds)
        row.update(stable=True, stable_value_g=self.current["value_g"],
                   stable_display_value=self.current["display_value"])
