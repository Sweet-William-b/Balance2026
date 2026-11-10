"""Stable visual evidence independent of speech; never invent standard weights."""
import math


def visual_candidates(segments, required_seconds=3.0, zero_digits=2):
    candidates = []
    for index, segment in enumerate(segments):
        value = segment.get("value_g")
        resolution = segment.get("resolution_g") or 0
        if value is None or not math.isfinite(value) or abs(value) <= zero_digits * resolution:
            continue
        start, end = segment["start"], segment["end"]
        if end - start < required_seconds - 1e-6:
            continue
        candidates.append({
            "candidate_id": f"visual-{index + 1}", "start": start, "end": end,
            "display_value": segment.get("display_value"), "display_unit": segment.get("unit"),
            "measured_value": value, "display_decimal_places": segment.get("display_decimal_places"),
            "display_reading_timestamp": segment.get("display_reading_timestamp", segment["confirmed_at"]),
            "confidence": segment.get("confidence"), "needs_review": True,
            "source": "visual_stable_segment", "standard_value_g": None,
            "value_source": segment.get("value_source"),
            "display_duration_seconds": segment.get("display_duration_seconds"),
        })
    return candidates
