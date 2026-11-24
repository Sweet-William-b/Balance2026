"""共享识别异常规则与测量人工核对；计量判定和识别可信度分开。"""
import json
import re
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from db import new_id, now_iso
from models import evidence, verification as vm
from . import audit, media
from .errors import ConflictError, ForbiddenError, NotFoundError, ValidationError


def anomalies(row):
    result = []
    if row.get("confidence") is not None and float(row["confidence"]) < 0.5:
        result.append("low_confidence")
    if row.get("normalized_g") is None or not row.get("raw_display_unit"):
        result.append("missing")
    if row.get("needs_review"):
        result.append("needs_review")
    if not row.get("measured_at"):
        result.append("missing_time")
    return result


def needs_review(row):
    return bool(anomalies(row)) and not bool(row.get("reviewed_at"))


def add_video_observations(measurements, recognition, candidates):
    """Explain observable screen evidence and compare with frozen range settings."""
    frames = {}
    for frame in recognition.get("frame_evidence") or []:
        at = frame.get("display_reading_timestamp")
        if at is None:
            at = frame.get("timestamp")
        if at is not None:
            frames[float(at)] = frame
    for candidate in candidates:
        at = candidate.get("display_reading_timestamp")
        if at is not None:
            frames.setdefault(float(at), candidate)
    ranges = recognition.get("range_evidence") or []
    for item in measurements:
        frame = frames.get(item.get("videoOffsetSec"))
        if frame:
            start = frame.get("stable_start", frame.get("start"))
            end = frame.get("stable_end", frame.get("end"))
            item["videoObservation"] = {
                "configuredMarker": recognition.get("stability_marker"),
                "intervalSeconds": round(end - start, 2) if start is not None and end is not None else None,
                "displaySeconds": frame.get("display_duration_seconds"),
                "unitSource": frame.get("display_unit_source") or frame.get("unit_source"),
                "unstableSymbolObserved": "°" in (frame.get("display_raw_ocr") or ""),
            }

        nominal = item["nominalG"]
        explicit = [r for r in ranges if nominal in r["nominals_g"] and nominal <= r["max_g"]]
        possible = explicit or [r for r in ranges if nominal <= r["max_g"] and not r["nominals_g"]]
        # A single range is unambiguous. For a dual range without a specific
        # binding, show the smallest compatible range as an advisory estimate.
        if not possible or len(explicit) > 1:
            continue
        if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", item.get("rawDisplayValue") or ""):
            continue
        unit = item.get("rawDisplayUnit")
        if unit not in ("g", "mg"):
            continue
        expected = min(possible, key=lambda r: r["max_g"])
        places = len(item["rawDisplayValue"].partition(".")[2])
        actual_mg = Decimal(1000 if unit == "g" else 1).scaleb(-places)
        expected_mg = Decimal(str(expected["division_mg"]))
        item["rangeObservation"] = {
            "expectedMaxG": expected["max_g"],
            "expectedDivisionMg": str(expected_mg),
            "displayDivisionMg": format(actual_mg, "f"),
            "basis": "configured" if explicit or len(ranges) == 1 else "smallest_compatible",
            "mismatch": actual_mg != expected_mg,
        }


def require_conditions(extra, measurements=(), *, complete=True):
    extra = extra or {}
    keys = ("cleanliness", "level_status", "inner_calib_result", "outer_calib_result")
    if complete and not all(extra.get(k) for k in keys):
        raise ValidationError("清洁、水平、内部校正、外部校验四项必须全部填写后才能提交或确认")
    abnormal = (any(extra.get(k) in ("abnormal", "fail") for k in keys) or
                any(m.get("judgement") == "fail" for m in measurements))
    if abnormal and str(extra.get("abnormal_note") or "").strip() in ("", "无"):
        raise ValidationError("存在异常或测量超差，必须填写异常现象及处置/报修说明")


def tail_measurement_candidate(context):
    tail = (context.get("recognition") or {}).get("unconfirmed_tail") or {}
    if (tail.get("display_unit") in ("g", "mg") or not tail.get("display_value")
            or tail.get("timestamp") is None):
        return None
    return {**tail, "candidate_id": "unconfirmed-tail", "source": "unconfirmed_tail",
            "display_reading_timestamp": tail["timestamp"]}


def validate_record(db, record, *, check_video=True):
    rows = vm.measurements_of(db, record["id"])
    snapshot = vm.snapshot_of(db, record["id"])
    if not snapshot or len(rows) != 9:
        raise ConflictError("需要完整的九次测量及配置快照")
    expected = {Decimal(str(w["nominal_g"])) for w in vm.snapshot_weights_of(db, snapshot["id"])}
    groups = {}
    for row in rows:
        nominal = Decimal(str(row["nominal_g"]))
        groups.setdefault(nominal, []).append(row)
        if snapshot.get("max_value_g") is None or nominal > Decimal(str(snapshot["max_value_g"])):
            raise ConflictError("砝码超过冻结的最大量程，不能提交或确认")
        if needs_review(row):
            raise ConflictError("存在低置信、缺失时间或待核对测量，请先逐项人工核对")
        if row.get("measured_at") is None:
            raise ConflictError("逐次测量时间必须完整")
        from .verification import judge
        if judge(row["normalized_g"], row["lower_limit_g"], row["upper_limit_g"]) != row["judgement"]:
            raise ConflictError("测量判定与限值不一致")
    if set(groups) != expected or len(groups) != 3 or any(len(g) != 3 for g in groups.values()):
        raise ConflictError("砝码组合与冻结配置不匹配，必须三组各三次")
    offsets = [r.get("video_offset_sec") for r in rows]
    if any(t is None for t in offsets) or len(set(offsets)) != 9:
        raise ConflictError("九次测量必须对应不同的视频取值位置")
    if check_video:
        duration = media.record_video_duration(db, record["id"])
        if duration is not None and any(not 0 <= t < duration for t in offsets):
            raise ConflictError("有测量位置超出原视频时长，请重新定位后再提交或确认")
    from .verification import _overall
    if _overall([r["judgement"] for r in rows]) != record["overall_result"]:
        raise ConflictError("总体结论与逐次判定不一致")
    require_conditions(vm.extra_of(db, record["id"]), rows)


def clean_edits(db, record, edits, actor, reason, *, previous_rows=None):
    from .verification import judge
    if not isinstance(edits, list) or not edits or len(edits) > 9:
        raise ValidationError("请提供 1 至 9 项测量核对内容")
    rows = (previous_rows if previous_rows is not None
            else {r["seq"]: r for r in vm.measurements_of(db, record["id"])})
    snapshot = vm.snapshot_of(db, record["id"])
    weights = vm.snapshot_weights_of(db, snapshot["id"]) if snapshot else []
    weights = sorted(weights, key=lambda w: float(w["nominal_g"]), reverse=True)
    duration = media.record_video_duration(db, record["id"])
    seen, cleaned = set(), []
    for edit in edits:
        if not isinstance(edit, dict):
            raise ValidationError("测量内容格式不正确")
        try:
            seq = int(edit["seq"])
        except (ValueError, TypeError, KeyError):
            raise ValidationError("测量次序必须为 1 至 9")
        if seq not in range(1, 10) or seq in seen:
            raise ValidationError("测量次序重复或超出范围")
        seen.add(seq)
        old = rows.get(seq)
        if old:
            weight = next((w for w in weights if Decimal(str(w["nominal_g"])) == Decimal(str(old["nominal_g"]))), None)
        else:
            weight = weights[(seq - 1) // 3] if len(weights) == 3 else None
        if not weight:
            raise ValidationError("缺少该测量的冻结砝码配置")
        display = str(edit.get("rawDisplayValue", (old or {}).get("raw_display_value", ""))).strip()
        unit = edit.get("rawDisplayUnit", (old or {}).get("raw_display_unit"))
        if not display:
            raise ValidationError(f"第 {seq} 次缺少示值，请回看录像后补录")
        if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", display) or len(display) > 32:
            raise ValidationError(f"第 {seq} 次示值须为有限十进制数")
        if unit not in ("g", "mg"):
            raise ValidationError(f"第 {seq} 次单位待核对，请回看原画面并选择 g 或 mg")
        try:
            value = Decimal(display) / (1000 if unit == "mg" else 1)
            offset = Decimal(str(edit.get("videoOffsetSec", (old or {}).get("video_offset_sec"))))
            if not offset.is_finite() or offset < 0 or offset > 86400:
                raise ValueError()
        except (ValueError, TypeError, InvalidOperation):
            raise ValidationError(f"第 {seq} 次视频位置须为 0 至 86400 秒，请定位原画面")
        if edit.get("retake") is True and duration is None:
            raise ValidationError("重测须关联原视频，才能核对替换位置")
        if duration is not None and float(offset) >= duration:
            raise ValidationError(f"第 {seq} 次位置超出原视频时长（{duration:.3f} 秒），请重新定位")
        measured = edit.get("measuredAt", (old or {}).get("measured_at"))
        try:
            if record.get("video_started_at"):
                expected_time = datetime.fromisoformat(record["video_started_at"]) + timedelta(seconds=float(offset))
                if measured and abs((datetime.fromisoformat(str(measured).replace("Z", "+00:00")) - expected_time).total_seconds()) > 1:
                    raise ValueError()
                measured = expected_time.isoformat(timespec="seconds")
            elif measured:
                measured = datetime.fromisoformat(str(measured).replace("Z", "+00:00")).isoformat(timespec="seconds")
            else:
                raise ValueError()
        except (ValueError, TypeError, OverflowError):
            raise ValidationError(f"第 {seq} 次测量时间须完整且与视频起点及时间位置一致")
        fields = dict(raw_display_value=display, raw_display_unit=unit,
                      decimal_places=len(display.split(".")[1]) if "." in display else 0,
                      normalized_g=float(value), measured_at=measured, video_offset_sec=float(offset),
                      lower_limit_g=weight["lower_limit_g"], upper_limit_g=weight["upper_limit_g"],
                      nominal_g=weight["nominal_g"],
                      group_index=(old or {}).get("group_index", (seq - 1) // 3 + 1),
                      repeat_index=(old or {}).get("repeat_index", (seq - 1) % 3 + 1),
                      judgement=judge(value, weight["lower_limit_g"], weight["upper_limit_g"]),
                      reviewed_by=actor["id"], reviewed_at=now_iso(), review_note=reason,
                      needs_review=0, is_corrected=int(not old or bool(old.get("is_corrected")) or
                          any((old or {}).get(k) != v for k, v in {
                              "raw_display_value": display, "raw_display_unit": unit,
                              "measured_at": measured, "video_offset_sec": float(offset)}.items())))
        if edit.get("candidateId"):
            candidates = json.loads(record.get("visual_candidates") or "[]")
            if edit["candidateId"] == "unconfirmed-tail":
                candidate = tail_measurement_candidate(json.loads(record.get("frozen_context") or "{}"))
            else:
                candidate = next((c for c in candidates if c["candidate_id"] == edit["candidateId"]), None)
            if not candidate:
                raise ValidationError("视觉候选不存在，请刷新后核对")
            fields["_candidate"] = candidate
        cleaned.append((seq, old, fields))
    return cleaned


def apply_edits(db, record, cleaned):
    evidence.capture_originals(db, record["id"])
    for seq, old, fields in cleaned:
        candidate = fields.pop("_candidate", None)
        if old is None:
            measurement_id = new_id()
            vm.insert_measurement(db, measurement_id=measurement_id, verification_id=record["id"], seq=seq,
                                  **{k: v for k, v in fields.items() if k not in
                                     ("reviewed_by", "reviewed_at", "review_note", "needs_review", "is_corrected")},
                                  confidence=None)
            evidence.manual_original(db, measurement_id, candidate)
        evidence.replace_measurement(db, record["id"], seq, fields)
    from .verification import _overall, compute_release_status
    rows = vm.measurements_of(db, record["id"])
    result = _overall([r["judgement"] for r in rows]) if len(rows) == 9 else None
    vm.set_results(db, record["id"], overall_result=result,
                   release_status=compute_release_status(vm.extra_of(db, record["id"]), result))


def edit_measurements(db, *, actor, record_id, edits, reason, expected_version, client_ip=None):
    from .verification import get_record
    with db.transaction():
        record = vm.find(db, record_id)
        if not record:
            raise NotFoundError("记录不存在")
        if record["operator_id"] != (actor or {}).get("id") or (actor or {}).get("role") != "operator":
            raise ForbiddenError("只能核对本人的记录")
        if record["status"] not in ("draft", "rejected", "pending_review"):
            raise ConflictError("已确认记录须申请受控更正")
        if type(expected_version) is not int or expected_version != record["version_no"]:
            raise ConflictError("记录已更新，请刷新后重新核对")
        reason = str(reason or "").strip()
        if not reason or reason == "无":
            raise ValidationError("请填写核对依据或修正原因")
        try:
            evidence.canonicalize_partial(db, record_id)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        cleaned = clean_edits(db, record, edits, actor, reason)
        retake_seqs = {int(edit["seq"]) for edit in edits if edit.get("retake") is True}
        old_offsets = {row["video_offset_sec"] for row in vm.measurements_of(db, record_id)}
        for seq, old, fields in cleaned:
            if seq in retake_seqs and (old is None or fields["video_offset_sec"] in old_offsets):
                raise ValidationError(f"第 {seq} 次重测须选择录像中的新位置，并保留原测量")
        if retake_seqs:
            offsets = {row["seq"]: row["video_offset_sec"] for row in vm.measurements_of(db, record_id)}
            offsets.update({seq: fields["video_offset_sec"] for seq, _, fields in cleaned})
            if any(list(offsets.values()).count(offsets[seq]) != 1 for seq in retake_seqs):
                raise ValidationError("重测的位置须与其他测量不同")
        if not evidence.claim_version(db, record_id, expected_version, record["status"]):
            raise ConflictError("记录已更新，请刷新")
        before = vm.measurements_of(db, record_id)
        apply_edits(db, record, cleaned)
        after = vm.measurements_of(db, record_id)
        after_value = ({"retake_seqs": sorted(retake_seqs), "measurements": after}
                       if retake_seqs else after)
        if record["status"] == "pending_review":
            evidence.recall_for_edit(db, record_id)
        vm.insert_version(db, version_id=new_id(), verification_id=record_id, version_no=expected_version + 1,
                          change_type="edit", changed_at=now_iso(), changed_by=actor["id"], reason=reason,
                          before_value=json.dumps(before, ensure_ascii=False, default=str),
                          after_value=json.dumps(after_value, ensure_ascii=False, default=str))
        audit.record(db, action="correct", actor=actor, target_type="verification", target_id=record_id,
                     before=before, after=edits, detail=reason, client_ip=client_ip)
    return get_record(db, record_id, actor=actor)
