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


def match_events(events, stable_segments, config, readings=None, stability_config=None):
    measurements, used = [], set()
    for i, event in enumerate(events):
        t = event["timestamp"]
        previous = events[i-1]["timestamp"] if i else -float("inf")
        following = events[i+1]["timestamp"] if i+1 < len(events) else float("inf")
        lower = max(t - config["before_seconds"], (previous+t)/2)
        upper = min(t + config["after_seconds"], (following+t)/2)
        candidates, rejected = [], []
        for j, segment in enumerate(stable_segments):
            if j in used:
                continue
            if config["ignore_unloaded_zero"] and event["standard_value_g"] != 0:
                if abs(segment["value_g"]) <= config["zero_tolerance_digits"] * segment["resolution_g"]:
                    continue
            start = max(segment["confirmed_at"], lower)
            end = min(segment["end"], upper)
            if start > end:
                continue
            at = min(max(t, start), end)
            # Coarse association only: keep implausible values in debug, never correct them.
            if event["standard_value_g"] and abs(segment["value_g"] - event["standard_value_g"]) > abs(event["standard_value_g"]) * config["max_relative_weight_difference"]:
                rejected.append({"segment_index": j, "value_g": segment["value_g"],
                                 "distance_seconds": abs(at-t), "reason": "weight_scale_mismatch"})
                continue
            candidates.append({"segment_index": j, "distance_seconds": abs(at-t),
                               "reading_timestamp": at, "value_g": segment["value_g"],
                               "stable_start": segment["start"], "stable_confirmed_at": segment["confirmed_at"],
                               "stable_end": segment["end"]})
        candidates.sort(key=lambda c: (c["distance_seconds"], c["stable_confirmed_at"]))
        row = {**event, "event_timestamp": t, "timestamp": t, "measured_value": None,
               "measured_unit": "g", "confidence": None, "status": "unmatched",
               "display_value": None, "display_unit": None, "display_decimal_places": None,
               "display_reading_timestamp": None, "display_raw_ocr": None, "display_corrected_ocr": None,
               "reason": "no_stable_interval_near_event", "match_candidates": candidates,
               "reason_message": "附近没有可关联的稳定读数。",
               "rejected_candidates": rejected, "match_relation": None}
        if not candidates and rejected:
            row["reason"] = "no_weight_compatible_stable_interval_near_event"
            row["reason_message"] = "附近的稳定读数与语音标准重量量级不符，不能关联。"
        if candidates:
            ambiguous = (len(candidates) > 1 and candidates[1]["distance_seconds"] - candidates[0]["distance_seconds"]
                         <= config["ambiguity_margin_seconds"])
            if ambiguous:
                row["reason"] = "ambiguous_stable_intervals"
                row["reason_message"] = "多个稳定区间与语音事件的时间距离接近，无法唯一确定。"
            else:
                chosen = candidates[0]
                j = chosen["segment_index"]
                segment = stable_segments[j]
                used.add(j)
                at = chosen["reading_timestamp"]
                relation = "before_speech" if at < t else "after_speech" if at > t else "during_speech"
                row.update(measured_value=segment["value_g"], timestamp=at, confidence=segment["confidence"],
                           status="matched", reason=None, reason_message=None, match_relation=relation,
                           stable_start=segment["start"], stable_end=segment["end"],
                           stable_confirmed_at=segment["confirmed_at"], display_unit=segment["unit"],
                           display_value=segment.get("display_value"),
                           display_decimal_places=segment.get("display_decimal_places"),
                           display_reading_timestamp=segment.get("display_reading_timestamp"),
                           display_raw_ocr=segment.get("display_raw_ocr"),
                           display_corrected_ocr=segment.get("display_corrected_ocr"),
                           stability_mode=segment.get("stability_mode", "identical_display"),
                           stability_tolerance_g=segment.get("tolerance_g"),
                           stable_max_observed_spread_g=segment.get("max_observed_spread_g"),
                           value_source=segment.get("value_source"),
                           display_selection_window_start=segment.get("display_selection_window_start"),
                           display_selection_window_end=segment.get("display_selection_window_end"),
                           display_duration_seconds=segment.get("display_duration_seconds"),
                           display_valid_duration_seconds=segment.get("display_valid_duration_seconds"))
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
