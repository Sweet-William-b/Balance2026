from bisect import bisect_left, bisect_right
from decimal import Decimal


def _display_at_speech(samples, segment, left, right, max_gap):
    """Use only observed, compatible samples; do not carry across a missing frame."""
    tolerance = segment.get("tolerance_g") or 0.0

    def eligible(row):
        value = row.get("value_g")
        return (value is not None and row.get("display_value") is not None
                and row.get("unit") == segment["unit"]
                and row.get("resolution_g") == segment["resolution_g"]
                and not row.get("reading_issue")
                and abs(value - segment["value_g"]) <= tolerance + 1e-12)

    votes = {}
    for i, sample in enumerate(samples):
        t = sample["timestamp"]
        if not eligible(sample):
            continue
        overlap = 0.0
        if i + 1 < len(samples):
            following = samples[i + 1]
            end = following["timestamp"]
            if (end - t <= max_gap and eligible(following)
                    and sample.get("track_id") == following.get("track_id")):
                overlap = max(0.0, min(end, right) - max(t, left))
        distance = max(left - t, t - right, 0.0)
        if distance > max_gap and not overlap:
            continue
        key = sample["display_value"]
        seconds, source, nearest = votes.get(key, (0.0, sample, distance))
        if (distance, -t) <= (nearest, -source["timestamp"]):
            source, nearest = sample, distance
        votes[key] = (seconds + overlap, source, nearest)
    if not votes:
        return None
    seconds, source, _ = max(votes.values(), key=lambda v: (round(v[0], 9), -v[2], v[1]["timestamp"]))
    return dict(value_g=source["value_g"], unit=source["unit"], display_value=source["display_value"],
                display_decimal_places=source.get("display_decimal_places"),
                display_reading_timestamp=source["timestamp"], display_raw_ocr=source.get("raw_ocr"),
                display_unit_source=source.get("unit_source"),
                display_corrected_ocr=source.get("corrected_ocr"),
                display_selection_window_start=left, display_selection_window_end=right,
                display_duration_seconds=seconds, display_valid_duration_seconds=sum(v[0] for v in votes.values()))


def _unit_confirmation_bridge(samples, times, segment, speech_start, speech_end, max_gap):
    start = segment["start"]
    i = bisect_left(times, speech_start)
    j = bisect_left(times, start)
    if j <= i or j == len(times) or times[j] != start:
        return None
    first, last = samples[i], samples[j]
    if (first["timestamp"] > speech_end or last.get("unit_source") != "lcd_current_pixels"
            or last.get("track_id") is None or last.get("unit") != segment["unit"]):
        return None
    expected = Decimal(segment["display_value"])
    scale = Decimal("0.001") if segment["unit"] == "mg" else Decimal(1)
    tolerance = Decimal(str(segment.get("tolerance_g") or 0)) + Decimal("1e-12")
    for k in range(i, j):
        row = samples[k]
        text = row.get("unitless_display_value")
        if (not text or row.get("track_id") != last["track_id"]
                or row.get("reading_issue") != "display_unit_absent" or times[k+1] - times[k] > max_gap
                or len(text.partition(".")[2]) != segment.get("display_decimal_places")
                or abs(Decimal(text) - expected) * scale > tolerance):
            return None
    return {"speech_sample_timestamp": first["timestamp"], "speech_sample_display_value": first["unitless_display_value"],
            "unit_first_seen_timestamp": start, "track_id": last["track_id"], "unitless_sample_count": j-i}


def unmatched_diagnostics(readings, lower, upper, event, config, stability_config):
    nearby = [r for r in readings if lower <= r["timestamp"] <= upper]
    required = max(stability_config["window_seconds"], stability_config["stable_seconds"])
    runs, current, previous, key = [], None, None, None
    compatible_count = 0
    for reading in nearby:
        value = reading.get("value_g")
        standard = event["standard_value_g"]
        compatible = value is not None and (standard == 0 or
                      abs(value-standard) <= abs(standard)*config["max_relative_weight_difference"])
        if not compatible:
            current = previous = key = None
            continue
        compatible_count += 1
        current_key = (reading.get("track_id"), reading.get("display_value"), reading.get("unit"),
                       reading.get("display_decimal_places"), reading.get("resolution_g"))
        t = reading["timestamp"]
        if (current is None or current_key != key or
                t-previous > stability_config["max_gap_seconds"]):
            current = {"start": t, "end": t, "duration_seconds": 0.0, "sample_count": 0,
                       "display_value": reading.get("display_value"), "display_unit": reading.get("unit"),
                       "display_decimal_places": reading.get("display_decimal_places"),
                       "track_id": reading.get("track_id")}
            runs.append(current)
        current.update(end=t, duration_seconds=round(t-current["start"], 6),
                       sample_count=current["sample_count"]+1)
        previous, key = t, current_key
    runs.sort(key=lambda run: (-run["duration_seconds"], abs(run["start"]-event["timestamp"])))
    longest = runs[0]["duration_seconds"] if runs else 0.0
    missing_units = sum(r.get("display_value") is not None and r.get("unit") is None for r in nearby)
    incomplete = sum(r.get("reading_issue") == "numeric_crop_incomplete" for r in nearby)
    causes = []
    if missing_units:
        causes.append("unit_missing")
    if incomplete:
        causes.append("numeric_crop_incomplete")
    duration_insufficient = (stability_config.get("require_identical_display", False)
                             and compatible_count and longest < required-1e-6)
    if duration_insufficient:
        causes.append("identical_display_duration_insufficient")
    primary_reason = "identical_display_duration_insufficient" if duration_insufficient else None
    return {"window_start": lower, "window_end": upper, "sample_count": len(nearby),
            "weight_compatible_sample_count": compatible_count,
            "missing_unit_sample_count": missing_units, "incomplete_numeric_sample_count": incomplete,
            "longest_identical_weight_compatible_run_seconds": round(longest, 6),
            "required_identical_seconds": required if stability_config.get("require_identical_display", False) else None,
            "observed_causes": causes,
            "stability_mode": ("identical_display" if stability_config.get("require_identical_display", False)
                               else "small_display_fluctuations"),
            "required_stable_seconds": required,
            "max_digit_fluctuation": stability_config["max_digit_fluctuation"],
            "primary_reason": primary_reason,
            "longest_observed_intervals": runs[:5],
            "evidence_scope": "OCR samples inside the event matching window; missing-unit counts include all nearby readings",
            "reset_counts": {reason: sum(r.get("stability_reset_reason") == reason for r in nearby)
                             for reason in sorted({r["stability_reset_reason"] for r in nearby
                                                   if r.get("stability_reset_reason")})}}


def audio_retry_indices(events, measurements, config):
    """Select events with a unique but substantially different visual weight."""
    threshold = config["max_relative_weight_difference"] / 2
    targets = {}
    for index, row in enumerate(measurements):
        event = events[index]
        if not 0 < event["end_timestamp"] - event["timestamp"] <= 8:
            continue
        if row["status"] == "matched":
            choices = row["match_candidates"]
        elif row["reason"] == "no_weight_compatible_stable_interval_near_event":
            choices = row["rejected_candidates"]
        else:
            continue
        if len(choices) != 1:
            continue
        weight = event["standard_value_g"]
        if weight > 0 and abs(choices[0]["value_g"] - weight) > threshold * weight:
            targets[index] = choices[0]["segment_index"]
    return targets


def accept_audio_retries(events, measurements, alternatives, stable_segments, config, readings, stability_config):
    """Accept an isolated re-transcript only if it resolves a unique visual match."""
    targets = audio_retry_indices(events, measurements, config)
    events = list(events)
    for index, alternative in alternatives.items():
        original = events[index]
        if (index not in targets or alternative["standard_value_g"] <= 0
                or alternative["standard_value_g"] == original["standard_value_g"]
                or alternative["measurement_index"] != original["measurement_index"]
                or alternative["standard_unit"] != original["standard_unit"]
                or abs(alternative["timestamp"] - original["timestamp"]) > 2.5
                or (index and alternative["timestamp"] <= events[index - 1]["timestamp"])
                or (index + 1 < len(events) and alternative["timestamp"] >= events[index + 1]["timestamp"])):
            continue
        trial_events = events.copy()
        trial_events[index] = {**alternative, "asr_retry": {"original_event": original}}
        trial = match_events(trial_events, stable_segments, config, readings, stability_config)
        selected = trial[index]
        if (selected["status"] != "matched" or len(selected["match_candidates"]) != 1
                or selected["match_candidates"][0]["segment_index"] != targets[index]
                or abs(selected["measured_value"] - alternative["standard_value_g"])
                > alternative["standard_value_g"] * config["max_relative_weight_difference"] / 2):
            continue
        fields = ("status", "display_reading_timestamp", "display_value", "display_unit", "measured_value")
        if any(any(old[key] != new[key] for key in fields)
               for i, (old, new) in enumerate(zip(measurements, trial)) if i != index):
            continue
        events, measurements = trial_events, trial
    return events, measurements


def flag_unresolved_audio_conflicts(events, measurements, stable_segments, config):
    """Expose the screen evidence while withholding an uncertain formal association."""
    for index, segment_index in audio_retry_indices(events, measurements, config).items():
        segment = stable_segments[segment_index]
        row = measurements[index]
        row["screen_review"] = {
            "source_segment_index": segment_index,
            "display_value": segment.get("display_value"),
            "display_unit": segment.get("unit"),
            "display_decimal_places": segment.get("display_decimal_places"),
            "display_reading_timestamp": segment.get("display_reading_timestamp"),
            "measured_value_g": segment["value_g"],
            "display_raw_ocr": segment.get("display_raw_ocr"),
        }
        if row["status"] == "matched":
            row.update(status="unmatched", reason="no_weight_compatible_stable_interval_near_event",
                       measured_value=None, display_value=None, display_unit=None,
                       display_decimal_places=None, confidence=None, match_relation=None,
                       display_reading_timestamp=None, display_raw_ocr=None, display_corrected_ocr=None)
        evidence = row["screen_review"]
        row["reason_message"] = (
            f"屏显 {evidence['display_value']} {evidence['display_unit']}，"
            "与语音标准重量量级不符，屏显证据待核对。")


def match_events(events, stable_segments, config, readings=None, stability_config=None):
    measurements, used = [], set()
    times = [row["timestamp"] for row in readings] if readings else []
    max_gap = (stability_config or {}).get("max_gap_seconds", .8)
    for i, event in enumerate(events):
        t = event["timestamp"]
        previous = events[i-1]["timestamp"] if i else -float("inf")
        following = events[i+1]["timestamp"] if i+1 < len(events) else float("inf")
        lower = max(t - config["before_seconds"], (previous+t)/2)
        boundary = (following+t)/2
        upper = min(t + config["after_seconds"], boundary)
        confirmation_grace = config.get("confirmation_grace_seconds", 0)
        speech_tolerance = config.get("speech_display_alignment_seconds")
        speech_end = (min(upper, max(t, event.get("end_timestamp") or t))
                      if speech_tolerance is not None else t)
        track_confirmation = bool(times and config.get("track_gray_unit_confirmation") and speech_end > t)
        unitless_at_speech_end = False
        if track_confirmation:
            last_spoken = bisect_right(times, speech_end) - 1
            unitless_at_speech_end = (last_spoken >= 0 and times[last_spoken] >= t
                                      and bool(readings[last_spoken].get("unitless_display_value")))
        candidates, delayed, rejected = [], [], []
        for j, segment in enumerate(stable_segments):
            if j in used:
                continue
            if config["ignore_unloaded_zero"] and event["standard_value_g"] != 0:
                if abs(segment["value_g"]) <= config["zero_tolerance_digits"] * segment["resolution_g"]:
                    continue
            bridge = None
            if track_confirmation and segment["start"] > speech_end and segment["confirmed_at"] < following:
                bridge = _unit_confirmation_bridge(readings, times, segment, t, speech_end, max_gap)
            start = max(segment["confirmed_at"], lower)
            end = min(segment["end"], upper)
            if confirmation_grace:
                # A loaded segment can begin during association and confirm later.
                # Keep both its evidence and confirmation within this event's side of the midpoint.
                if not bridge and segment["confirmed_at"] > min(boundary, upper+confirmation_grace):
                    continue
                start = max(segment["start"], lower)
            if bridge:
                start, end = segment["start"], min(segment["end"], following)
            if start > end:
                continue
            at = min(max(t, start), end)
            distance = max(t-end, start-speech_end, 0)
            if bridge:
                pool = delayed
            elif (speech_tolerance is not None and distance > speech_tolerance
                  or unitless_at_speech_end and start > speech_end):
                rejected.append({"segment_index": j, "value_g": segment["value_g"],
                                 "distance_seconds": distance, "reason": "outside_speech_display_alignment"})
                continue
            else:
                pool = candidates
            # Coarse association only: keep implausible values in debug, never correct them.
            if event["standard_value_g"] and abs(segment["value_g"] - event["standard_value_g"]) > abs(event["standard_value_g"]) * config["max_relative_weight_difference"]:
                rejected.append({"segment_index": j, "value_g": segment["value_g"],
                                 "distance_seconds": distance, "reason": "weight_scale_mismatch"})
                continue
            pool.append({"segment_index": j, "distance_seconds": distance,
                               "reading_timestamp": at, "value_g": segment["value_g"],
                               "stable_start": segment["start"], "stable_confirmed_at": segment["confirmed_at"],
                               "stable_end": segment["end"]})
            if bridge:
                pool[-1]["unit_confirmation_bridge"] = bridge
        delayed_confirmation = not candidates and bool(delayed) and not any(
            r["reason"] == "weight_scale_mismatch" for r in rejected)
        if delayed_confirmation:
            candidates = delayed
        candidates.sort(key=lambda c: (c["distance_seconds"], c["stable_confirmed_at"]))
        row = {**event, "event_timestamp": t, "timestamp": t, "measured_value": None,
               "measured_unit": "g", "confidence": None, "status": "unmatched",
               "display_value": None, "display_unit": None, "display_decimal_places": None,
               "display_reading_timestamp": None, "display_raw_ocr": None, "display_corrected_ocr": None,
               "reason": "no_stable_interval_near_event", "match_candidates": candidates,
               "reason_message": "附近没有可关联的稳定读数。",
               "rejected_candidates": rejected, "match_relation": None}
        if not candidates and any(r["reason"] == "outside_speech_display_alignment" for r in rejected):
            row["reason"] = "no_stable_display_at_speech"
            row["reason_message"] = "播报时段附近没有可确认的稳定屏显示值。"
        elif not candidates and rejected:
            row["reason"] = "no_weight_compatible_stable_interval_near_event"
            row["reason_message"] = "附近的稳定读数与语音标准重量量级不符，不能关联。"
        if candidates:
            covers_event = confirmation_grace and candidates[0]["distance_seconds"] == 0
            ambiguous = (len(candidates) > 1 and candidates[1]["distance_seconds"] - candidates[0]["distance_seconds"]
                         <= (0 if covers_event else config["ambiguity_margin_seconds"]))
            if ambiguous:
                row["reason"] = "ambiguous_stable_intervals"
                row["reason_message"] = "多个稳定区间与语音事件的时间距离接近，无法唯一确定。"
            else:
                chosen = candidates[0]
                j = chosen["segment_index"]
                segment = stable_segments[j]
                used.add(j)
                at = chosen["reading_timestamp"]
                relation = "before_speech" if at < t else "after_speech" if at > speech_end else "during_speech"
                display = segment
                if speech_tolerance is not None and times:
                    left, right = max(t, chosen["stable_start"]), min(speech_end, chosen["stable_end"])
                    if delayed_confirmation:
                        left, right = at, segment["confirmed_at"]
                    elif left > right:
                        left = right = at
                    sample_left = bisect_left(times, max(segment["start"], left-max_gap))
                    sample_right = bisect_right(times, min(segment["end"], right+max_gap))
                    selected = _display_at_speech(readings[sample_left:sample_right], segment, left, right, max_gap)
                    if selected is not None:
                        display = {**segment, **selected, "value_source": (
                            "first_confirmed_display_after_speech" if delayed_confirmation
                            else "observed_display_at_speech")}
                    else:
                        row["display_selection_fallback"] = "stable_segment_representative"
                if delayed_confirmation:
                    row["unit_confirmation_bridge"] = chosen["unit_confirmation_bridge"]
                row.update(measured_value=display["value_g"], timestamp=at, confidence=segment["confidence"],
                           status="matched", reason=None, reason_message=None, match_relation=relation,
                           stable_start=segment["start"], stable_end=segment["end"],
                           stable_confirmed_at=segment["confirmed_at"], display_unit=segment["unit"],
                           display_value=display.get("display_value"),
                           display_decimal_places=display.get("display_decimal_places"),
                           display_reading_timestamp=display.get("display_reading_timestamp"),
                           display_raw_ocr=display.get("display_raw_ocr"),
                           display_unit_source=display.get("display_unit_source"),
                           display_corrected_ocr=display.get("display_corrected_ocr"),
                           stability_mode=segment.get("stability_mode", "identical_display"),
                           stability_tolerance_g=segment.get("tolerance_g"),
                           stable_max_observed_spread_g=segment.get("max_observed_spread_g"),
                           value_source=display.get("value_source"),
                           display_selection_window_start=display.get("display_selection_window_start"),
                           display_selection_window_end=display.get("display_selection_window_end"),
                           display_duration_seconds=display.get("display_duration_seconds"),
                           display_valid_duration_seconds=display.get("display_valid_duration_seconds"))
        if row["status"] == "unmatched" and readings is not None and stability_config is not None:
            row["unmatched_diagnostics"] = unmatched_diagnostics(
                readings, lower, upper, event, config, stability_config)
            diagnostic = row["unmatched_diagnostics"]
            if (row["reason"] == "no_stable_interval_near_event" and
                    diagnostic["primary_reason"] == "identical_display_duration_insufficient"):
                row["reason"] = diagnostic["primary_reason"]
                row["reason_message"] = (
                    "有效识别样本中，相同示值、单位与小数位的最长连续时长为 "
                    f"{diagnostic['longest_identical_weight_compatible_run_seconds']:.2f} 秒，"
                    f"未达到 {diagnostic['required_identical_seconds']:.2f} 秒的稳定要求。")
        measurements.append(row)
    return measurements
