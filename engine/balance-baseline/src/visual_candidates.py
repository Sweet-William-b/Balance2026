"""Stable visual evidence independent of speech; never invent standard weights."""
import math
from bisect import bisect_left, bisect_right


def possible_continuation(previous, segment, track_id, readings, max_gap, zero_digits):
    """Link adjacent evidence only when current-pixel samples support both segments."""
    resolution = segment.get("resolution_g") or 0
    if (not resolution or previous.get("resolution_g") != resolution
            or previous.get("unit") != segment.get("unit")
            or abs(segment["start"] - previous["end"]) > max_gap):
        return None
    tolerance = zero_digits * resolution + 1e-12
    if abs(previous["value_g"] - segment["value_g"]) > tolerance:
        return None

    supporting = []
    for row in readings:
        if row.get("track_id") != track_id:
            return None
        if (row.get("confidence") or 0) < .5:
            continue
        value = row.get("value_g")
        if row.get("value") == 0:
            return None
        if value is None:
            continue
        if (row.get("unit") != segment["unit"] or not math.isfinite(value)
                or any(abs(value - anchor) > tolerance
                       for anchor in (previous["value_g"], segment["value_g"]))):
            return None
        supporting.append(row["timestamp"])
    if len(supporting) >= 2:
        return {"first_support_timestamp": supporting[0],
                "last_support_timestamp": supporting[-1],
                "supporting_sample_count": len(supporting)}
    return None


def looks_like_unload_drift(segment, readings, track_id, resolution, zero_digits):
    """Require exact same-track zero observations on both sides of tiny drift."""
    if track_id is None or not resolution or abs(segment["value_g"]) > 2 * zero_digits * resolution:
        return False
    start, end = segment["start"], segment["end"]
    zeros = [r["timestamp"] for r in readings
             if r.get("track_id") == track_id and r.get("value_g") == 0
             and r.get("unit") == segment["unit"] and (r.get("confidence") or 0) >= .5]
    return sum(start - 2.5 <= time < start for time in zeros) >= 2 and any(
        end < time <= end + 2.5 for time in zeros)


def visual_candidates(segments, required_seconds=3.0, zero_digits=2, readings=None,
                      *, matched_timestamps=None):
    candidates = []
    readings = readings or []
    times = [r["timestamp"] for r in readings]
    previous = None
    previous_track = None
    previous_id = None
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
        if matched_timestamps is not None and at not in matched_timestamps:
            nearby = readings[bisect_left(times, start - 2.5):bisect_right(times, end + 2.5)]
            if looks_like_unload_drift(segment, nearby, source.get("track_id"), resolution, zero_digits):
                continue
        separation = "first_visible_candidate"
        continuation = None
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
            track_id = source.get("track_id")
            if not zeros and track_id is not None and track_id == previous_track:
                # A rolling window can restart with a start time before the
                # previous segment ends. Inspect the overlap in that case.
                left, right = sorted((previous["end"], start))
                bridge = readings[bisect_right(times, left):bisect_left(times, right)]
                continuation = possible_continuation(previous, segment, track_id, bridge,
                                                     required_seconds, zero_digits)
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
        if continuation is not None:
            candidate["possible_continuation"] = {"previous_candidate_id": previous_id, **continuation}
        candidates.append(candidate)
        previous = segment
        previous_track = source.get("track_id")
        previous_id = candidate["candidate_id"]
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
