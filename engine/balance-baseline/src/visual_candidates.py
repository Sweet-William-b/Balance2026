"""Stable visual evidence independent of speech; never invent standard weights."""
import math
from bisect import bisect_left, bisect_right


def overlapping_display(a, b):
    if not a or not b:
        return False
    aw, ah, bw, bh = a[2]-a[0], a[3]-a[1], b[2]-b[0], b[3]-b[1]
    if min(aw, ah, bw, bh) <= 0 or max(aw, bw) > 2*min(aw, bw) or max(ah, bh) > 2*min(ah, bh):
        return False
    w = max(0, min(a[2], b[2])-max(a[0], b[0]))
    h = max(0, min(a[3], b[3])-max(a[1], b[1]))
    return w*h >= .65*min(aw*ah, bw*bh)


def unstable_transition(previous, segment, track_id, readings, max_gap, zero_digits, screen_match=None):
    """Use consecutive current-screen evidence, not missing OCR or elapsed time."""
    marker_run, numeric_run = [], []
    tolerance = zero_digits * max(previous.get("resolution_g") or 0,
                                  segment.get("resolution_g") or 0) + 1e-12
    same_format = (previous["unit"] == segment["unit"]
                   and previous.get("resolution_g") == segment.get("resolution_g"))
    for row in readings:
        time = row["timestamp"]
        same_track = (screen_match(row) if screen_match is not None else row.get("track_id") == track_id)
        marker = row.get("reading_issue") in ("display_unstable_marker", "display_unit_absent")
        value = row.get("value_g")
        numeric = (same_format and not row.get("stable") and (row.get("confidence") or 0) >= .5
                   and value is not None and math.isfinite(value)
                   and row.get("unit") == segment["unit"]
                   and row.get("resolution_g") == segment.get("resolution_g")
                   and all(abs(value - anchor["value_g"]) > tolerance for anchor in (previous, segment)))
        for run, supported, kind in ((marker_run, marker, "screen_status"),
                                     (numeric_run, numeric, "changing_digits")):
            if not same_track or not supported or (run and not 0 < time - run[-1][0] <= max_gap):
                run.clear()
            if not same_track or not supported:
                continue
            run.append((time, value))
            if len(run) < 3 or time - run[0][0] < .5:
                continue
            if kind == "changing_digits" and max(v for _, v in run) - min(v for _, v in run) <= tolerance:
                continue
            return {"kind": kind, "first_timestamp": run[0][0], "last_timestamp": time,
                    "supporting_sample_count": len(run)}
    return None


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


def fragmented_platform(previous, segment, readings, screen_match, max_gap, zero_digits):
    """Keep a compatible display platform across OCR loss, without claiming a new weighing."""
    resolution = segment.get("resolution_g") or 0
    duration = segment["start"]-previous["end"]
    if (not resolution or not 0 <= duration <= max_gap or previous["unit"] != segment["unit"]
            or previous.get("resolution_g") != resolution):
        return None
    anchors = previous["value_g"], segment["value_g"]
    tolerance = zero_digits * resolution + 1e-12
    if abs(anchors[0]-anchors[1]) > tolerance:
        return None
    support, conflict = 0, 0
    for row in readings:
        if not screen_match(row) or (row.get("confidence") or 0) < .5:
            continue
        value = row.get("value_g")
        if row.get("value") == 0:
            return None
        if value is None:
            continue
        if row.get("unit") == segment["unit"] and all(abs(value-v) <= tolerance for v in anchors):
            support += 1
        else:
            conflict += 1
    if conflict >= 2 or (duration > 3 and support < 2):
        return None
    return {"kind": "compatible_platform_across_ocr_gap", "gap_seconds": duration,
            "supporting_sample_count": support}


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


def first_sustained_display(readings, unit, track_id, policy_seconds, max_gap):
    """Select a real sample from the first nearly full window of unchanged display."""
    start, previous_at, key, count = None, None, None, 0
    for row in readings:
        at = row["timestamp"]
        display = row.get("display_value")
        if (not display or row.get("unit") != unit or row.get("track_id") != track_id
                or row.get("unit_source") in (None, "unknown", "recent_same_roi", "confirmed_fixed_range")
                or (row.get("confidence") or 0) < .5):
            start, previous_at, key, count = None, None, None, 0
            continue
        if display != key or previous_at is None or at-previous_at > max_gap:
            start, key, count = at, display, 0
        count += 1
        previous_at = at
        if count >= 3 and at-start >= policy_seconds-.02:
            return row, start
    return None


def visual_candidates(segments, required_seconds=3.0, zero_digits=2, readings=None,
                      *, matched_timestamps=None, use_unstable_transitions=False, max_sample_gap=.8):
    candidates = []
    readings = readings or []
    times = [r["timestamp"] for r in readings]
    previous = None
    previous_track = None
    previous_roi = None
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
        transition = None
        if previous is not None:
            between = readings[bisect_left(times, previous["end"]):bisect_right(times, start)]
            track_id = source.get("track_id")
            source_roi = source.get("roi")
            same_track = track_id is not None and track_id == previous_track
            related_display = use_unstable_transitions and overlapping_display(previous_roi, source_roi)

            def screen_match(row):
                return ((same_track and row.get("track_id") == track_id)
                        or (related_display and (overlapping_display(row.get("roi"), previous_roi)
                                                 or overlapping_display(row.get("roi"), source_roi))))

            zeros = [r["timestamp"] for r in between
                     if (r.get("confidence") or 0) >= .5
                     and screen_match(r)
                     and ((r.get("value_g") is not None and r.get("resolution_g")
                           and abs(r["value_g"]) <= zero_digits * r["resolution_g"])
                          or (r.get("value") == 0 and r.get("display_value") is not None
                              and r.get("reading_issue") in (None, "", "unit_missing")))]
            separation = ("observed_unload" if len(zeros) >= 2 and zeros[-1] - zeros[0] >= .3
                          else "independence_not_proven")
            if use_unstable_transitions and (same_track or related_display) and separation == "independence_not_proven":
                interior = readings[bisect_right(times, previous["end"]):bisect_left(times, start)]
                transition = unstable_transition(previous, segment, track_id, interior, max_sample_gap, zero_digits,
                                                 screen_match)
                if transition is not None:
                    separation = "observed_unstable_transition"
            if separation == "independence_not_proven" and not zeros and same_track:
                # A rolling window can restart with a start time before the
                # previous segment ends. Inspect the overlap in that case.
                left, right = sorted((previous["end"], start))
                bridge = readings[bisect_right(times, left):bisect_left(times, right)]
                continuation = possible_continuation(previous, segment, track_id, bridge,
                                                     required_seconds, zero_digits)
            if (continuation is None and use_unstable_transitions and (same_track or related_display)
                    and separation == "independence_not_proven" and not zeros):
                continuation = fragmented_platform(previous, segment, between, screen_match,
                                                   4*required_seconds, zero_digits)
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
        if use_unstable_transitions and source.get("track_id") is not None:
            samples = readings[bisect_left(times, start):bisect_right(times, end)]
            initial = first_sustained_display(samples, segment["unit"], source["track_id"],
                                              required_seconds, max_sample_gap)
            if initial is not None:
                first, initial_start = initial
                candidate.update(initial_display={
                    "display_value": first["display_value"], "display_unit": first["unit"],
                    "measured_value": first["value_g"], "display_reading_timestamp": first["timestamp"],
                    "source_roi": first.get("roi"), "unit_source": first.get("unit_source"),
                    "start": initial_start, "end": first["timestamp"],
                    "raw_ocr": first.get("raw_ocr"), "corrected_ocr": first.get("corrected_ocr"),
                })
        if continuation is not None:
            candidate["possible_continuation"] = {"previous_candidate_id": previous_id, **continuation}
        if transition is not None:
            candidate["unstable_transition"] = {"previous_candidate_id": previous_id, **transition}
        candidates.append(candidate)
        previous = segment
        previous_track = source.get("track_id")
        previous_roi = source.get("roi")
        previous_id = candidate["candidate_id"]
    return candidates


def silent_weighings(candidates, readings, min_band_ratio=1.25):
    """Retain review groups when vision cannot separate stable platforms."""
    groups = []
    for candidate in candidates:
        if not groups or candidate["separation_evidence"] in ("observed_unload", "observed_unstable_transition"):
            groups.append([])
        groups[-1].append(candidate)
    times = [row["timestamp"] for row in readings]
    results = []
    for index, group in enumerate(groups):
        last = group[-1]
        tail = readings[bisect_right(times, last["end"]):]
        zeros = []
        for row in tail:
            if row.get("track_id") != last["source_track_id"] or row["timestamp"]-last["end"] > 5:
                break
            value = row.get("value_g")
            if ((row.get("value") == 0 or (value is not None and abs(value) <= 2*(row.get("resolution_g") or 0)))
                    and (row.get("confidence") or 0) >= .5):
                zeros.append(row["timestamp"])
                if len(zeros) >= 2 and zeros[-1]-zeros[0] >= .3:
                    break
            elif row.get("value") is not None:
                zeros = []
        closed = (len(zeros) >= 2 and zeros[-1]-zeros[0] >= .3
                  and last["source_track_id"] is not None)
        if index + 1 < len(groups):
            transition = groups[index + 1][0].get("unstable_transition", {})
            closed = closed or transition.get("previous_candidate_id") == last["candidate_id"]
        same_platform = all(c.get("possible_continuation", {}).get("previous_candidate_id") == previous["candidate_id"]
                            for previous, c in zip(group, group[1:]))
        selected = next((c for c in group if c.get("initial_display")), group[0])
        observation = selected.get("initial_display", selected)
        resolved = closed and same_platform
        status = "observed_round" if resolved else "observed_platform" if same_platform else "needs_review"
        results.append({"round_id": index+1, "status": status,
                        "candidate_ids": [c["candidate_id"] for c in group],
                        "selected_candidate_id": selected["candidate_id"] if resolved else None,
                        "display_value": observation["display_value"] if same_platform else None,
                        "display_unit": observation["display_unit"] if same_platform else None,
                        "display_reading_timestamp": observation["display_reading_timestamp"] if same_platform else None,
                        "measured_value": observation["measured_value"] if same_platform else None,
                        "standard_value_g": None, "band": None,
                        "reason": None if resolved else "platform_selection_ambiguous" if not same_platform else "unload_not_observed"})
        if not same_platform and selected.get("initial_display"):
            results[-1]["review_observation"] = {"candidate_id": selected["candidate_id"], **observation}
    ordered = sorted((r for r in results if r["status"] == "observed_round" and r["measured_value"] > 0),
                     key=lambda r: r["measured_value"])
    boundaries = [i for i in range(1, len(ordered))
                  if ordered[i]["measured_value"] / ordered[i-1]["measured_value"] >= min_band_ratio]
    if len(boundaries) == 2:
        a, b = boundaries
        for label, band in zip(("low", "mid", "high"), (ordered[:a], ordered[a:b], ordered[b:])):
            for result in band:
                result["band"] = label
    return results


def unconfirmed_tail(readings, zero_digits=2, *, max_gap=None):
    """Expose a final observed reading without pretending it is confirmed stable."""
    if not readings:
        return None
    row = readings[-1]
    if row.get("stable") or row.get("value") in (None, 0):
        return None
    if (row.get("value_g") is not None and row.get("resolution_g")
            and abs(row["value_g"]) <= zero_digits * row["resolution_g"]):
        return None
    tail = dict(display_value=row.get("display_value"), display_unit=row.get("unit"),
                measured_value=row.get("value_g"), timestamp=row["timestamp"],
                unit_source=row.get("unit_source"), confidence=row.get("confidence"),
                source_roi=row.get("roi"), source_track_id=row.get("track_id"),
                raw_ocr=row.get("raw_ocr"), corrected_ocr=row.get("corrected_ocr"),
                status="insufficient_stable_evidence", needs_review=True)
    if max_gap and row.get("unit") and row.get("track_id") is not None:
        start = row["timestamp"]
        count = 0
        for sample in reversed(readings):
            if (sample.get("track_id") != row["track_id"] or start-sample["timestamp"] > max_gap
                    or sample.get("unit_source") in (None, "unknown", "recent_same_roi", "confirmed_fixed_range")
                    or (sample.get("confidence") or 0) < .5
                    or (sample.get("display_value"), sample.get("unit")) != (tail["display_value"], tail["display_unit"])):
                break
            start = sample["timestamp"]
            count += 1
        if count >= 3 and row["timestamp"]-start >= 1.5:
            tail.update(start=start, observed_seconds=row["timestamp"]-start,
                        supporting_sample_count=count, reason="clip_ended_before_stability_confirmation")
    return tail


def confirm_silent_tail(tail, candidates, readings, duration, max_gap, min_seconds):
    """Accept short, exact current-pixel evidence only at EOF after a visible separator."""
    if (not min_seconds or not tail or not candidates or not tail.get("measured_value")
            or tail.get("supporting_sample_count", 0) < 5
            or tail.get("observed_seconds", 0) < min_seconds
            or not 0 <= duration-tail["timestamp"] <= max_gap):
        return None
    previous = candidates[-1]
    if tail["start"] <= previous["end"]:
        return None
    track = tail["source_track_id"]
    def same_screen(row):
        return ((track is not None and track >= 0 and row.get("track_id") == track)
                or overlapping_display(row.get("roi"), tail["source_roi"]))
    if not same_screen({"track_id": previous["source_track_id"], "roi": previous["source_roi"]}):
        return None
    if not all(same_screen(row) for row in readings[-tail["supporting_sample_count"]:]):
        return None
    last = readings[-1]
    places = previous.get("display_decimal_places")
    unit = previous["display_unit"]
    resolution = previous.get("resolution_g")
    if resolution is None and places is not None and unit in ("g", "mg", "kg"):
        resolution = 10.0 ** ({"kg": 3, "g": 0, "mg": -3}[unit] - places)
    anchors = {"unit": previous["display_unit"], "value_g": previous["measured_value"],
               "resolution_g": resolution}
    bridge = [row for row in readings if previous["end"] < row["timestamp"] < tail["start"]]
    separator = unstable_transition(anchors, last, track, bridge, max_gap, 2, same_screen)
    if not separator:
        return None
    return {**tail, "status": "observed_short_tail", "display_reading_timestamp": tail["timestamp"],
            "reason": "short_eof_stability_policy", "unstable_transition": separator,
            "standard_value_g": None, "band": None, "candidate_ids": [], "selected_candidate_id": None}
