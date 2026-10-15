"""九次证据草稿：原始识别、人工修正和当前配置分别保留。"""
from pathlib import Path
from decimal import Decimal, InvalidOperation
from datetime import timedelta
import json
import math
import re

from db import new_id, now_iso, now, parse_iso, to_iso
from models import records as model, catalog as catalog_model, accounts as people
from . import audit
from .errors import ValidationError, ForbiddenError, NotFoundError, ConflictError


def owned(db, actor, ident, edit=False, allow_pending=False):
    row = model.find(db, ident)
    if not row:
        raise NotFoundError("校验草稿不存在")
    allowed = row["created_by"] == actor["id"] or (actor["role"] == "reviewer" and not edit)
    if not allowed:
        audit.record(db, action="access_denied", result="denied", actor=actor,
                     target_type="verification", target_id=ident, detail="超出记录授权范围")
        raise ForbiddenError("无权访问这条校验记录")
    if edit and row["status"] not in (("draft", "rejected", "pending_review") if allow_pending else ("draft", "rejected")):
        raise ConflictError("该记录当前不可编辑")
    return row


def raw_result(db, record, runs=None):
    run = (next((r for r in runs if r["id"] == record.get("latest_run_id")), None) if runs is not None
           else model.run(db, record["latest_run_id"]) if record.get("latest_run_id") else None)
    latest = run
    if run and run["status"] != "done":
        run = next((r for r in (runs if runs is not None else model.runs(db, record["id"])) if r["status"] == "done"), None)
    if not run:
        return {}, latest
    try:
        value = json.loads((Path(run["output_dir"])/"result.json").read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}, latest
    except (OSError, ValueError):
        return {}, latest


def get(db, actor, ident):
    row = owned(db, actor, ident)
    raw, latest = raw_result(db, row)
    config = model.snapshot(db, row["config_snapshot_id"])
    video = model.file(db, row["video_file_id"]) if row["video_file_id"] else None
    result = dict(id=ident, recordNo=row["record_no"], status=row["status"], version=row["version_no"],
        balanceId=row["balance_id"], weightSetId=row["weight_set_id"], operatorId=row["operator_id"], templateVersion=row["template_version"],
        department=row["department"], videoStartedAt=row["video_started_at"],
        videoStartConfirmed=bool(row["video_start_confirmed"]), remark=row["remark"],
        recognizedOperatorCode=row["recognized_operator_code"], identityNote=row["identity_note"],
        configuration=config, extras=model.extra(db, ident), latestRunId=row["latest_run_id"],
        runStatus=latest["status"] if latest else None, videoUrl=f"/api/records/{ident}/video" if video else None,
        videoInfo=json.loads(latest["video_info"]) if latest else {},
        candidates=raw.get("visual_candidates", []), engineWarnings=raw.get("warnings", []), measurements=[])
    warnings = []
    if not video:
        warnings.append("视频证据尚未导入")
    if latest and latest["status"] in ("failed", "stopped", "interrupted"):
        warnings.append(latest["error"] or "识别未完成，可保留草稿后重新识别")
    person = people.find_by_id(db, row["operator_id"]) if row["operator_id"] else None
    recognized = row["recognized_operator_code"]
    if not person or person["status"] != "active":
        warnings.append("请选择有效校验人员")
    elif recognized and recognized.upper() not in {str(person.get("employee_code") or "").upper(), person["login_name"].upper()}:
        warnings.append("视频人员与所选人员不一致，需核实并记录原因")
    if row["operator_id"] != row["created_by"]:
        warnings.append("所选校验人员与登录人员不同，提交前需授权核实")
    if not config or not config["ranges"] or any(not w.get("range_id") for w in config["weights"]):
        warnings.append("量程、分度值或砝码配置尚未完整，当前仅保存核对草稿")
    current_balance = next((b for b in catalog_model.balances(db) if b["id"] == row["balance_id"]), None)
    if current_balance and current_balance["status"] != "active":
        warnings.append("当前天平已停用，请核对受控配置")
    if raw.get("balance_id") and config and raw["balance_id"].upper() != config["balance_serial_no"].upper():
        warnings.append("视频天平编号与受控配置不一致，请核实")
    if not row["weight_set_id"]:
        warnings.append("请选择整盒砝码套装")
    if not row["video_start_confirmed"]:
        warnings.append("请核对视频开始拍摄时间，逐次绝对时间尚未确认")
    seen = set()
    for m in model.measurements(db, ident):
        evidence = m["evidence"]
        if m["candidate_id"]:
            if m["candidate_id"] in seen:
                warnings.append("同一视觉候选被重复分配，需核对")
            seen.add(m["candidate_id"])
        result["measurements"].append(dict(seq=m["seq"], index=m["repeat_index"], group=m["group_index"],
            standard=m["nominal_g"], rangeId=m["range_id"], display=m["raw_display_value"], unit=m["raw_display_unit"],
            measured=m["normalized_g"], offset=m["video_offset_sec"], displayTimestamp=m["display_timestamp"],
            measurementDatetime=m["measured_at"], confidence=m["confidence"], reviewed=bool(m["reviewed"]),
            needsReview=bool(m["needs_review"]), candidateId=m["candidate_id"],
            originalDisplay=m["original_raw_value"], originalUnit=m["original_raw_unit"],
            changed=bool(m["is_corrected"]), changeReason=m["corrected_reason"], evidence=evidence))
    if any(not m["reviewed"] or m["measured"] is None for m in result["measurements"]):
        warnings.append("九次测量尚未全部核对完成")
    result["warnings"] = list(dict.fromkeys(warnings))
    from . import workflow
    result.update(evaluation=workflow.assess(db, row, raw), rejectReason=row["reject_reason"],
        submittedAt=row["submitted_at"], reviewedAt=row["reviewed_at"], lockedAt=row["locked_at"], correctsId=row["corrects_id"],
        identityReviewRequestedAt=row["identity_review_requested_at"], measurementExceptionNote=row["measurement_exception_note"],
        operatorSignature=json.loads(row["operator_signature_json"]) if row["operator_signature_json"] else None,
        operatorSignedAt=row["operator_signed_at"],
        reviewerSignature=json.loads(row["reviewer_signature_json"]) if row["reviewer_signature_json"] else None,
        history=model.history(db, ident), corrections=model.corrections(db, ident), relatedRecords=model.related(db, ident))
    result["overallResult"] = result["evaluation"]["overallResult"]
    result["dailyReleaseStatus"] = result["evaluation"]["dailyReleaseStatus"]
    result["operatorDetails"] = ((result["operatorSignature"] or {}).get("selectedOperator") or
        {k: (person or {}).get(k) for k in ("id", "login_name", "display_name", "employee_code")})
    return result


def new_snapshot(db, record, balance, weight_set):
    ident = new_id()
    ranges = balance["ranges"]
    model.insert(db, "config_snapshot", dict(id=ident, verification_id=record["id"], version_no=record["version_no"],
        balance_serial_no=balance["serial_no"], balance_model=balance["model"],
        max_value_g=max((r["max_value_g"] for r in ranges), default=None),
        division_mg=ranges[0]["division_mg"] if len(ranges) == 1 else None,
        rule_version=balance["rule_version"], tolerance_pct="0.05", weight_set_no=weight_set["set_no"] if weight_set else None,
        balance_config_version=balance["config_version"], weight_set_config_version=weight_set["config_version"] if weight_set else None,
        balance_effective_at=balance["effective_at"], weight_set_effective_at=weight_set["effective_at"] if weight_set else None,
        catalog_json=json.dumps({"balance": balance, "weightSet": weight_set}, ensure_ascii=False),
        captured_at=now_iso()))
    for r in ranges:
        model.insert(db, "config_snapshot_range", dict(id=new_id(), snapshot_id=ident, source_range_id=r["id"],
            range_index=r["range_index"], max_value_g=r["max_value_g"], division_mg=r["division_mg"], tolerance_pct=r["tolerance_pct"]))
    for w in balance["weights"]:
        model.insert(db, "config_snapshot_weight", dict(id=new_id(), snapshot_id=ident, range_id=w["range_id"],
            nominal_g=w["nominal_g"], lower_limit_g=w["lower_limit_g"], upper_limit_g=w["upper_limit_g"], repeat_count=3))
    return ident


def normalized(display, unit):
    if display is None or display == "":
        return None, None, None
    if not isinstance(display, str) or not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", display) or len(display) > 40:
        raise ValidationError("示值需填写屏幕原始数字，保留全部小数位")
    if unit not in (None, "", "g", "mg"):
        raise ValidationError("单位只能选择 g 或 mg")
    number = Decimal(display)
    if abs(number) > Decimal("1000000000"):
        raise ValidationError("示值超出可保存范围")
    from .rules import normalized as exact
    value = exact(display, unit) if unit else None
    return display, str(value) if unit else None, len(display.split(".")[1]) if "." in display else 0


def source_offset(value, duration=None):
    if value is None or value == "":
        return None
    try:
        result = float(value)
        if not math.isfinite(result) or result < 0 or result > 1e9 or (duration and result > duration):
            raise ValueError()
        return result
    except (ValueError, TypeError):
        raise ValidationError("视频位置需为片长范围内的非负秒数")


def save(db, actor, data, ident=None):
    with db.transaction():
        before = owned(db, actor, ident, edit=True, allow_pending=True) if ident else None
        before_view = get(db, actor, ident) if before else None
        if before and (isinstance(data.get("version"), bool) or before["version_no"] != data.get("version")):
            raise ConflictError("草稿已被修改，请刷新后再保存")
        if before and any(r["status"] == "running" for r in model.runs(db, ident)):
            raise ConflictError("识别正在运行，请完成或中止后保存")
        stamp = now_iso()
        if not before:
            ident = new_id()
            model.insert(db, "verification", dict(id=ident, record_no="V"+now().strftime("%Y%m%d%H%M%S")+ident[:8],
                status="draft", version_no=1, created_at=stamp, created_by=actor["id"], operator_id=actor["id"],
                remark="无", updated_at=stamp))
            model.insert(db, "verification_extra", dict(verification_id=ident))
            for seq in range(1, 10):
                model.insert(db, "verification_measurement", dict(id=new_id(), verification_id=ident, seq=seq,
                    group_index=(seq-1)//3+1, repeat_index=(seq-1)%3+1, needs_review=1))
        record = model.find(db, ident)
        version = record["version_no"] + (1 if before else 0)
        person_id = data.get("operatorId") or record["operator_id"] or actor["id"]
        person = people.find_by_id(db, person_id)
        if not person or person["role"] != "operator" or person["status"] != "active":
            raise ValidationError("请选择在用的校验人员")
        balance_id = data.get("balanceId", record["balance_id"])
        weight_id = data.get("weightSetId", record["weight_set_id"])
        balance = next((b for b in catalog_model.balances(db) if b["id"] == balance_id), None)
        weight_set = next((w for w in catalog_model.weight_sets(db) if w["id"] == weight_id), None)
        if balance_id and (not balance or (balance["status"] != "active" and (not before or balance_id != before["balance_id"]))):
            raise ValidationError("请选择有效天平")
        if weight_id and (not weight_set or (weight_set["status"] != "active" and (not before or weight_id != before["weight_set_id"]))):
            raise ValidationError("请选择有效砝码套装")
        confirmed = data.get("videoStartConfirmed", bool(record["video_start_confirmed"])) is True
        started = data.get("videoStartedAt", record["video_started_at"]) or None
        if started:
            try:
                moment = parse_iso(started)
                if moment.tzinfo is None:
                    moment = moment.replace(tzinfo=now().tzinfo)
                started = to_iso(moment)
            except (ValueError, TypeError):
                raise ValidationError("视频开始拍摄时间无效")
        elif confirmed:
            raise ValidationError("请先填写视频开始拍摄时间")
        constrained = before and (before["status"] == "pending_review" or before["corrects_id"])
        if constrained:
            if balance_id != record["balance_id"] or weight_id != record["weight_set_id"] or person_id != record["operator_id"] or started != record["video_started_at"] or confirmed != bool(record["video_start_confirmed"]) or data.get("refreshConfig"):
                raise ValidationError("待复核/更正版本保留人员、设备、套装和拍摄时间；需变更时请先核实或退回处理")
        amendment = str(data.get("amendmentReason") or "").strip()[:2000]
        if before and before["status"] == "pending_review" and not amendment:
            raise ValidationError("待复核期间修改必须填写修改说明，保存后需重新提交")
        snapshot_id = record["config_snapshot_id"]
        config_changed = balance_id != record["balance_id"] or weight_id != record["weight_set_id"] or data.get("refreshConfig") is True or (started != record["video_started_at"] and not constrained)
        if started and config_changed:
            balance = catalog_model.as_of(db, "balance", balance_id, started) or balance
            weight_set = catalog_model.as_of(db, "weight_set", weight_id, started) or weight_set
        if balance and weight_set and (not snapshot_id or config_changed):
            available = {Decimal(str(i["nominal_g"])) for i in weight_set["items"]}
            if any(Decimal(str(w["nominal_g"])) not in available for w in balance["weights"]):
                raise ValidationError("砝码套装不包含该天平所需的全部标准砝码")
        if balance and (not snapshot_id or config_changed):
            snapshot_id = new_snapshot(db, {**record, "version_no": version}, balance, weight_set)
        elif not balance:
            snapshot_id = None
        values = dict(balance_id=balance_id, weight_set_id=weight_id, operator_id=person_id,
            department=str(data.get("department", record["department"]) or (balance or {}).get("department") or "").strip()[:64] or None,
            video_started_at=started, video_start_confirmed=int(confirmed),
            verified_on=started[:10] if started else None, time_status="complete" if confirmed else "missing",
            identity_note=str(data.get("identityNote", record["identity_note"]) or "").strip()[:1000] or None,
            remark=str(data.get("remark", record["remark"]) or "无").strip()[:255], config_snapshot_id=snapshot_id,
            measurement_exception_note=str(data.get("measurementExceptionNote", record["measurement_exception_note"]) or "").strip()[:2000] or None,
            version_no=version, updated_at=stamp)
        if before and before["status"] == "pending_review":
            values.update(status="draft", submitted_at=None, submitted_by=None, operator_signed_at=None, operator_signature_json=None,
                          reviewer_id=None, reviewed_at=None, reviewed_by=None, reviewer_signed_at=None, reviewer_signature_json=None)
        model.update(db, "verification", ident, values)
        config = model.snapshot(db, snapshot_id)
        weights = config["weights"] if config else []
        raw, run = raw_result(db, record)
        candidates = {c["candidate_id"]: c for c in raw.get("visual_candidates", [])}
        proposed = data.get("measurements", [])
        if not isinstance(proposed, list) or any(not isinstance(m, dict) for m in proposed) or (proposed and (len(proposed) != 9 or {m.get("seq") for m in proposed} != set(range(1, 10)))):
            raise ValidationError("草稿必须保持序号 1～9 的九个测量位置")
        supplied = {m["seq"]: m for m in proposed}
        duration = json.loads(run["video_info"]).get("duration") if run else None
        used = set()
        for old in model.measurements(db, ident):
            new = supplied.get(old["seq"], {})
            chosen_id = new.get("candidateId", old["candidate_id"]) or None
            evidence = old["evidence"]
            selection_changed = chosen_id != old["candidate_id"]
            if chosen_id and (chosen_id not in candidates or chosen_id in used):
                raise ValidationError("视觉候选不存在或已被另一条测量使用")
            if chosen_id:
                used.add(chosen_id)
            if selection_changed:
                evidence = candidates.get(chosen_id, {})
            default_display = evidence.get("display_value") if selection_changed else old["raw_display_value"]
            default_unit = evidence.get("display_unit") if selection_changed else old["raw_display_unit"]
            default_offset = evidence.get("display_reading_timestamp", evidence.get("timestamp")) if selection_changed else old["video_offset_sec"]
            display, value, decimals = normalized(new.get("display", default_display), new.get("unit", default_unit))
            unit = new.get("unit", default_unit) or None
            offset = source_offset(new.get("offset", default_offset), duration)
            changed = (display != old["raw_display_value"] or unit != old["raw_display_unit"]
                       or offset != old["video_offset_sec"] or selection_changed)
            reason = str(new.get("changeReason") or "").strip()
            if changed and old["raw_display_value"] is not None and not reason:
                raise ValidationError(f"第 {old['seq']} 次的修正需填写原因")
            reviewed = new.get("reviewed", bool(old["reviewed"])) is True
            if changed:
                reviewed = new.get("reviewed") is True
            if config_changed or started != record["video_started_at"] or confirmed != bool(record["video_start_confirmed"]):
                reviewed = False
            if reviewed and (value is None or offset is None or not confirmed):
                raise ValidationError(f"第 {old['seq']} 次需补齐示值、单位、视频位置并核对起始时间后确认")
            weight = weights[(old["seq"]-1)//3] if len(weights) == 3 else {}
            at = to_iso(parse_iso(started) + timedelta(seconds=offset)) if confirmed and offset is not None else None
            update = dict(nominal_g=weight.get("nominal_g"), range_id=weight.get("range_id"),
                lower_limit_g=weight.get("lower_limit_g"), upper_limit_g=weight.get("upper_limit_g"),
                raw_display_value=display, raw_display_unit=unit, normalized_g=value, decimal_places=decimals,
                video_offset_sec=offset, measured_at=at, time_source="manual_video_start" if at else None,
                candidate_id=chosen_id, evidence_json=json.dumps(evidence, ensure_ascii=False),
                confidence=evidence.get("confidence"), display_timestamp=evidence.get("display_reading_timestamp"),
                reviewed=int(reviewed), needs_review=int(not reviewed),
                original_raw_value=old["original_raw_value"] if old["original_raw_value"] is not None else evidence.get("display_value", old["raw_display_value"] if old["raw_display_value"] is not None else display),
                original_raw_unit=old["original_raw_unit"] or evidence.get("display_unit") or old["raw_display_unit"] or unit)
            if changed:
                update.update(is_corrected=1, corrected_at=stamp, corrected_by=actor["id"], corrected_reason=reason or "人工补充缺失示值")
            model.update(db, "verification_measurement", old["id"], update)
        extras = data.get("extras", {})
        if not isinstance(extras, dict):
            raise ValidationError("附加状态需为对象")
        allowed = {"inner_calib_method": {"automatic", "manual", "NA", None},
                   "inner_calib_result": {"pass", "fail", "na", None},
                   "cleanliness": {"ok", "abnormal", None}, "level_status": {"ok", "abnormal", None}}
        extra_values = {}
        for key, options in allowed.items():
            if key in extras:
                if not isinstance(extras[key], (str, type(None))) or extras[key] not in options:
                    raise ValidationError("记录表附加状态无效")
                extra_values[key] = extras[key]
        if extra_values:
            model.update(db, "verification_extra", ident, {**extra_values, "updated_at": stamp, "updated_by": actor["id"]})
        if "abnormal_note" in extras:
            model.update(db, "verification_extra", ident, {"abnormal_note": str(extras["abnormal_note"] or "").strip()[:2000] or None})
        from .workflow import recalculate
        recalculate(db, ident)
        after = get(db, actor, ident)
        model.version(db, model.find(db, ident), actor, before_view, after, amendment or "保存核对草稿", "edit" if before else "create")
        audit.record(db, action="correct" if any(m["changed"] for m in after["measurements"]) else "config_change",
                     actor=actor, target_type="verification", target_id=ident, detail="保存草稿及核对痕迹", before=before,
                     after={"version": version, "recordNo": after["recordNo"]})
        return get(db, actor, ident)


def import_result(db, actor, ident, result, run_id):
    with db.transaction():
        record = owned(db, actor, ident, edit=True)
        before = get(db, actor, ident)
        if len(result.raw.get("measurements", [])) != 9:
            raise ValidationError("引擎未返回完整九个测量位置，原草稿已保留")
        candidates = result.raw.get("visual_candidates", [])
        by_id = {c["candidate_id"]: c for c in candidates}
        for old, found in zip(model.measurements(db, ident), result.raw.get("measurements", [])):
            evidence = by_id.get(found.get("candidate_id"), found)
            offset = found.get("display_reading_timestamp", found.get("timestamp"))
            at = to_iso(parse_iso(record["video_started_at"]) + timedelta(seconds=offset)) if record["video_start_confirmed"] and offset is not None else None
            model.update(db, "verification_measurement", old["id"], dict(
                raw_display_value=found.get("display_value"), raw_display_unit=found.get("display_unit"),
                normalized_g=found.get("measured_value"), decimal_places=found.get("display_decimal_places"),
                video_offset_sec=offset,
                display_timestamp=found.get("display_reading_timestamp"), measured_at=at,
                time_source="manual_video_start" if at else None,
                confidence=found.get("confidence"), candidate_id=found.get("candidate_id"),
                evidence_json=json.dumps(evidence, ensure_ascii=False), reviewed=0, needs_review=1,
                original_raw_value=found.get("display_value"), original_raw_unit=found.get("display_unit"),
                is_corrected=0, corrected_reason=None, corrected_by=None, corrected_at=None))
        model.update(db, "verification", ident, dict(recognized_operator_code=result.operator_id,
            latest_run_id=run_id, version_no=record["version_no"]+1, updated_at=now_iso()))
        from .workflow import recalculate
        recalculate(db, ident)
        updated = model.find(db, ident)
        model.version(db, updated, actor, before, get(db, actor, ident), "保存原始识别结果")
        audit.record(db, action="import", actor=actor, target_type="verification", target_id=ident,
                     detail="识别完成，原始结果与视觉候选已保留", after={"runId": run_id})


def plan(db, actor, ident):
    record = owned(db, actor, ident, edit=True)
    snap = model.snapshot(db, record["config_snapshot_id"])
    return {"weights": [dict(nominal_g=w["nominal_g"], range_id=w["range_id"]) for w in snap["weights"]]
            if snap and len(snap["weights"]) == 3 else []}
