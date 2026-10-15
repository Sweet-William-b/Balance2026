"""从稳定平台构建视觉候选，以受控砝码计划建立九次预期槽位。"""
from math import isfinite
from decimal import Decimal, InvalidOperation
import re


def group_for(value, weights):
    ranked = sorted((abs(value - float(w["nominal_g"])) / float(w["nominal_g"]), i)
                    for i, w in enumerate(weights) if float(w["nominal_g"]) > 0)
    if not ranked or ranked[0][0] > .5:
        return None
    if len(ranked) > 1 and ranked[1][0] - ranked[0][0] < .1:
        return None
    return ranked[0][1]


def unloaded_between(rows, start, end):
    zeros = []
    for r in rows:
        if not start <= r["timestamp"] <= end or (r.get("confidence") or 0) < .5:
            continue
        known_zero = r.get("value_g") is not None and r.get("resolution_g") and abs(r["value_g"]) <= 2 * r["resolution_g"]
        raw = r.get("display_value")
        # 0 g 与 0 mg 都是卸载证据；仅使用精确零，不为 0.01 等未知单位数字换算。
        # 此判断只分隔称量，不补写 reading.unit/value_g，也不放宽稳定平台要求。
        exact_zero = False
        if isinstance(raw, str) and re.fullmatch(r"[+-]?\d+(?:\.\d+)?", raw) and r.get("reading_issue") in (None, "", "unit_missing"):
            try:
                exact_zero = Decimal(raw) == 0
            except InvalidOperation:
                pass
        if known_zero or exact_zero:
            zeros.append(r["timestamp"])
    return len(zeros) >= 2 and max(zeros) - min(zeros) >= .3


def visual_candidates(segments, readings, weights=()):
    episodes = []
    for number, segment in enumerate(sorted(segments, key=lambda s: s["start"])):
        value, resolution = segment.get("value_g"), segment.get("resolution_g")
        if value is None or not isfinite(value) or not resolution or abs(value) <= 2 * resolution:
            continue
        at = segment.get("display_reading_timestamp")
        if at is None:
            at = segment["confirmed_at"]
        source = next((r for r in readings if abs(r["timestamp"] - at) < 1e-5), {})
        candidate = dict(candidate_id=f"visual-{number + 1}", measured_value=value, measured_unit="g",
            display_value=segment.get("display_value"), display_unit=segment.get("unit"),
            display_decimal_places=segment.get("display_decimal_places"), confidence=segment.get("confidence"),
            timestamp=at, display_reading_timestamp=at, stable_start=segment["start"],
            stable_end=segment["end"], stable_confirmed_at=segment["confirmed_at"],
            display_raw_ocr=segment.get("display_raw_ocr"), display_corrected_ocr=segment.get("display_corrected_ocr"),
            stability_mode=segment.get("stability_mode", "identical_display"),
            value_source=segment.get("value_source"), unit_source=source.get("unit_source"),
            group_index=group_for(value, weights), match_relation="visual_stability",
            status="matched", needs_review=True, episode_members=[number + 1])
        previous = episodes[-1] if episodes else None
        close_value = previous and abs(candidate["measured_value"]-previous["measured_value"]) <= max(abs(value)*.1, resolution*20)
        same_group = previous and (candidate["group_index"] == previous["group_index"]
            if weights and candidate["group_index"] is not None else close_value)
        # 缺单位等造成的稳定平台碎片不能直接计为下一次称量。
        if same_group and not unloaded_between(readings, previous["stable_end"], segment["start"]):
            members = previous["episode_members"] + candidate["episode_members"]
            start, end = previous["stable_start"], candidate["stable_end"]
            if segment["end"] - segment["start"] > previous.get("selected_duration", previous["stable_end"]-previous["stable_start"]):
                candidate["candidate_id"] = previous["candidate_id"]
                candidate["selected_duration"] = segment["end"]-segment["start"]
                episodes[-1] = candidate
            episodes[-1].update(stable_start=start, stable_end=end, episode_members=members)
        else:
            candidate["selected_duration"] = segment["end"]-segment["start"]
            episodes.append(candidate)
    return episodes


def match_plan(plan, segments, readings):
    weights = plan.get("weights", [])
    if weights and (len(weights) != 3 or len({float(w["nominal_g"]) for w in weights}) != 3):
        raise ValueError("Measurement plan requires exactly three distinct weights")
    candidates = visual_candidates(segments, readings, weights)
    slots, warnings = [], []
    for group in range(3):
        weight = weights[group] if weights else {}
        nearby = [c for c in candidates if c["group_index"] == group] if weights else []
        if len(nearby) > 3:
            warnings.append(f"visual_group_{group + 1}_extra_candidates")
        for repeat in range(3):
            row = dict(measurement_index=repeat + 1, group_index=group + 1,
                standard_value_g=float(weight["nominal_g"]) if weight else None,
                range_id=weight.get("range_id"), measured_value=None, measured_unit="g",
                display_value=None, display_unit=None, display_decimal_places=None,
                timestamp=None, event_timestamp=None, status="unmatched", needs_review=True,
                reason="visual_measurement_missing" if weights else "configuration_required",
                reason_message="未找到可唯一分配的独立稳定称量，请对照视频核对。" if weights else "尚未选择砝码计划，请配置天平后核对视觉候选。")
            if repeat < len(nearby):
                row.update(nearby[repeat], group_index=group + 1, reason=None, reason_message=None)
            slots.append(row)
    if not weights:
        warnings.append("measurement_plan_not_configured")
    if any(c["group_index"] is None for c in candidates):
        warnings.append("unassigned_visual_candidates")
    if any(r["status"] != "matched" for r in slots):
        warnings.append("expected_measurements_incomplete")
    return slots, candidates, warnings
