"""Stable visual evidence independent of speech; never invent standard weights."""
import math
from bisect import bisect_left, bisect_right


def visual_candidates(segments, required_seconds=3.0, zero_digits=2, readings=None):
    candidates = []
    readings = readings or []
    times = [r["timestamp"] for r in readings]
    previous = None
    previous_track = None
    for index, segment in enumerate(segments):
        value = segment.get("value_g")
        resolution = segment.get("resolution_g") or 0
        if value is None or not math.isfinite(value) or abs(value) <= zero_digits * resolution:
            continue
        start, end = segment["start"], segment["end"]
        if end - start < required_seconds - 1e-6:
            continue
        at = segment.get("display_reading_timestamp", segment["confirmed_at"])
        position = bisect_left(times, at)
        source = readings[position] if position < len(times) and abs(times[position] - at) < 1e-5 else {}
        separation = "first_visible_candidate"
        if previous is not None:
            between = readings[bisect_left(times, previous["end"]):bisect_right(times, start)]
            zeros = [r["timestamp"] for r in between
                     if (r.get("confidence") or 0) >= .5
                     and source.get("track_id") is not None
                     and source["track_id"] == previous_track
                     and r.get("track_id") == source["track_id"]
                     and ((r.get("value_g") is not None and r.get("resolution_g")
                           and abs(r["value_g"]) <= zero_digits * r["resolution_g"])
                          or (r.get("value") == 0 and r.get("display_value") is not None
                              and r.get("reading_issue") in (None, "", "unit_missing")))]
            separation = ("observed_unload" if len(zeros) >= 2 and zeros[-1] - zeros[0] >= .3
                          else "independence_not_proven")
        candidate = {
            "candidate_id": f"visual-{index + 1}", "start": start, "end": end,
            "display_value": segment.get("display_value"), "display_unit": segment.get("unit"),
            "measured_value": value, "display_decimal_places": segment.get("display_decimal_places"),
            "display_reading_timestamp": segment.get("display_reading_timestamp", segment["confirmed_at"]),
            "confidence": segment.get("confidence"), "needs_review": True,
            "source": "visual_stable_segment", "standard_value_g": None,
            "value_source": segment.get("value_source"),
            "display_duration_seconds": segment.get("display_duration_seconds"),
            "source_segment_index": index,
            "source_track_id": source.get("track_id"), "source_roi": source.get("roi"),
            "unit_source": source.get("unit_source"),
            "stable_confirmed_at": segment["confirmed_at"],
            "separation_evidence": separation,
            "display_raw_ocr": segment.get("display_raw_ocr"),
            "display_corrected_ocr": segment.get("display_corrected_ocr"),
            "display_selection_window_start": segment.get("display_selection_window_start"),
            "display_selection_window_end": segment.get("display_selection_window_end"),
            "display_valid_duration_seconds": segment.get("display_valid_duration_seconds"),
            "stability_mode": segment.get("stability_mode"),
        }
        candidates.append(candidate)
        previous = segment
        previous_track = source.get("track_id")
    return candidates


def unconfirmed_tail(readings, zero_digits=2):
    """Expose a final observed reading without pretending it is confirmed stable."""
    if not readings:
        return None
    row = readings[-1]
    if row.get("stable") or row.get("value") in (None, 0):
        return None
    if (row.get("value_g") is not None and row.get("resolution_g")
            and abs(row["value_g"]) <= zero_digits * row["resolution_g"]):
        return None
    return dict(display_value=row.get("display_value"), display_unit=row.get("unit"),
                measured_value=row.get("value_g"), timestamp=row["timestamp"],
                unit_source=row.get("unit_source"), confidence=row.get("confidence"),
                source_roi=row.get("roi"), source_track_id=row.get("track_id"),
                raw_ocr=row.get("raw_ocr"), corrected_ocr=row.get("corrected_ocr"),
                status="insufficient_stable_evidence", needs_review=True)
