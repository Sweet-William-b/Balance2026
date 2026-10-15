"""事务化提交、复核、身份差异授权及保留原件的受控更正。"""
import hashlib
import json
from pathlib import Path
from datetime import timedelta
from db import new_id, now_iso, parse_iso, to_iso
from models import records as model, accounts as people, catalog
from . import rules, audit
from .errors import ValidationError, ConflictError, ForbiddenError, NotFoundError


def owner(db, actor, ident, **kwargs):
    from .records import owned
    return owned(db, actor, ident, **kwargs)


def detail(db, actor, ident):
    from .records import get
    return get(db, actor, ident)


def check_version(row, body):
    if isinstance(body.get("version"), bool) or body.get("version") != row["version_no"]:
        raise ConflictError("记录版本已改变，请重新载入后操作")


def reviewer(actor, record):
    if actor["role"] != "reviewer":
        raise ForbiddenError("该操作仅允许复核确认人员执行")
    if actor["id"] in (record["created_by"], record["operator_id"]):
        raise ForbiddenError("校验与复核须由不同人员完成")


def signature(actor, selected_operator=None):
    fields = ("id", "login_name", "display_name", "employee_code", "role")
    result = {k: actor.get(k) for k in fields}
    if selected_operator:
        result["selectedOperator"] = {k: selected_operator.get(k) for k in fields}
    return json.dumps(result, ensure_ascii=False)


def identity(db, row, config, raw, context=None):
    person = context.people.get(row["operator_id"]) if context else people.find_by_id(db, row["operator_id"]) if row["operator_id"] else None
    reasons = []
    code = (row.get("recognized_operator_code") or "").upper()
    if code and person and code not in {str(person.get("employee_code") or "").upper(), person["login_name"].upper()}:
        reasons.append("视频人员编号与所选人员不一致")
    if row["operator_id"] != row["created_by"]:
        reasons.append("所选校验人员与登录建档人员不同")
    video_balance = raw.get("balance_id")
    if video_balance and config and video_balance.upper() != config["balance_serial_no"].upper():
        reasons.append("视频天平编号与所选设备不一致")
    payload = [row["created_by"], row["operator_id"], row["video_file_id"], row.get("recognized_operator_code"),
               row["balance_id"], video_balance, row.get("identity_note"), (person or {}).get("employee_code")]
    fingerprint = hashlib.sha256(json.dumps(payload, ensure_ascii=False).encode()).hexdigest()
    valid = bool(row.get("identity_authorized_by") and row.get("identity_authorization_fingerprint") == fingerprint)
    return dict(reasons=reasons, required=bool(reasons), authorized=valid, fingerprint=fingerprint,
                requestedAt=row.get("identity_review_requested_at"), authorizedAt=row.get("identity_authorized_at"),
                authorizedBy=row.get("identity_authorized_by"), authorizationReason=row.get("identity_authorization_reason"))


def assess(db, row, raw=None, context=None):
    if row["status"] == "confirmed" and row.get("evaluation_json"):
        return json.loads(row["evaluation_json"])
    if raw is None:
        from .records import raw_result
        raw, _ = raw_result(db, row, runs=context.runs[row["id"]] if context else None)
    config = context.snapshots.get(row["config_snapshot_id"]) if context else model.snapshot(db, row["config_snapshot_id"])
    measurements = context.measurements[row["id"]] if context else model.measurements(db, row["id"])
    extra = context.extras.get(row["id"], {}) if context else model.extra(db, row["id"])
    result = rules.evaluate(row, config, measurements, extra)
    def block(field, message):
        result["blockers"].append(dict(field=field, message=message))
    person = context.people.get(row["operator_id"]) if context else people.find_by_id(db, row["operator_id"]) if row["operator_id"] else None
    if not person or person["role"] != "operator" or person["status"] != "active":
        block("operator", "请选择有效校验人员")
    file = context.files.get(row["video_file_id"]) if context else model.file(db, row["video_file_id"]) if row["video_file_id"] else None
    if not file or not Path(file["abs_path"]).is_file():
        block("video", "视频证据未导入或文件缺失")
    if any(r["status"] == "running" for r in (context.runs[row["id"]] if context else model.runs(db, row["id"]))):
        block("video", "识别正在运行")
    snapshot_invalid = False
    for kind, ident, version_key, effective_key in (("balance", row["balance_id"], "balance_config_version", "balance_effective_at"),
                                                    ("weight_set", row["weight_set_id"], "weight_set_config_version", "weight_set_effective_at")):
        current = context.current[kind].get(ident) if context else catalog.current_status(db, kind, ident)
        if not current or (current["status"] != "active" and not row.get("corrects_id")):
            block("configuration", "天平或整盒砝码套装缺失/已停用"); snapshot_invalid = True
        if config and row["video_started_at"]:
            effective = config.get(effective_key)
            if not effective or parse_iso(effective) > parse_iso(row["video_started_at"]):
                block("configuration", "配置生效时间晚于拍摄时间，请按受控资料核实适用版本"); snapshot_invalid = True
            applicable = (context.as_of(kind, ident, row["video_started_at"]) if context else catalog.as_of(db, kind, ident, row["video_started_at"])) if ident else None
            if applicable and config.get(version_key) != applicable["config_version"] and not row.get("corrects_id"):
                block("configuration", "拍摄时间对应的配置版本已变化，请采用适用台账版本后重新核对"); snapshot_invalid = True
    if snapshot_invalid:
        for item in result["items"]:
            item["judgement"] = "undetermined"
        result["overallResult"] = "undetermined"
        if result["dailyReleaseStatus"] != "unusable":
            result["dailyReleaseStatus"] = "undetermined"
    ident = identity(db, row, config, raw, context=context)
    result["identityReview"] = ident
    if ident["required"] and not ident["authorized"]:
        block("identity", "；".join(ident["reasons"])+"，须先申请复核人员核实")
    if not row.get("recognized_operator_code") and not (row.get("identity_note") or "").strip():
        block("identity", "未识别到人员卡，请填写人工选择人员的核实说明")
    candidates = raw.get("visual_candidates", [])
    used = [m["candidate_id"] for m in measurements if m["candidate_id"]]
    if len(used) != len(set(used)):
        block("measurements", "同一视觉候选被重复使用")
    if len(candidates) > 9 or any(c.get("group_index") is None for c in candidates):
        if not (row.get("measurement_exception_note") or "").strip():
            block("measurements", "存在多余或未分组候选，请填写候选取舍核实说明")
    by_id = {c["candidate_id"]: c for c in candidates}
    if any(m["candidate_id"] in by_id and by_id[m["candidate_id"]].get("group_index") not in (None, m["group_index"]-1) for m in measurements):
        if not (row.get("measurement_exception_note") or "").strip():
            block("measurements", "视觉候选被分配到不同砝码组，请填写候选取舍核实说明")
    duration = (raw.get("metrics", {}).get("video_metadata") or {}).get("duration")
    for m in measurements:
        offset = m["video_offset_sec"]
        if offset is not None and duration and offset > duration:
            block(f"measurement:{m['seq']}", f"第 {m['seq']} 次视频位置超出片长")
        if offset is not None and row["video_start_confirmed"] and row["video_started_at"]:
            expected = to_iso(parse_iso(row["video_started_at"])+timedelta(seconds=offset))
            if m["measured_at"] != expected:
                block(f"measurement:{m['seq']}", f"第 {m['seq']} 次绝对时间与视频位置不一致，请重新保存核对")
    if result["blockers"] and result["dailyReleaseStatus"] == "usable":
        result["dailyReleaseStatus"] = "undetermined"
    result["readyToSubmit"] = not result["blockers"]
    return result


def recalculate(db, ident):
    row = model.find(db, ident)
    result = assess(db, row)
    model.update(db, "verification", ident, dict(overall_result=result["overallResult"], release_status=result["dailyReleaseStatus"],
                                                  evaluation_json=json.dumps(result, ensure_ascii=False)))
    rows = {v["seq"]: v for v in model.measurements(db, ident)}
    for m in result["items"]:
        found = rows.get(m["seq"])
        if found:
            model.update(db, "verification_measurement", found["id"], dict(judgement=m["judgement"], normalized_g=m["normalizedG"]))
    model.update(db, "verification_extra", ident, dict(outer_calib_result={"pass": "pass", "fail": "fail"}.get(result["overallResult"])))
    return result


def verify_video(db, row):
    file = model.file(db, row["video_file_id"])
    if not file or not file.get("sha256"):
        raise ValidationError("视频证据缺少完整性索引，请恢复或重新导入")
    digest = hashlib.sha256()
    try:
        with Path(file["abs_path"]).open("rb") as source:
            for chunk in iter(lambda: source.read(1024*1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise ValidationError("视频证据不可读取") from exc
    if digest.hexdigest() != file["sha256"]:
        raise ValidationError("视频证据与导入时的校验值不一致，请恢复原始证据")


def ensure_ready(result):
    if result["blockers"]:
        raise ValidationError("尚不能提交/确认："+"；".join(dict.fromkeys(b["message"] for b in result["blockers"])))


def submit(db, actor, ident, body):
    owner(db, actor, ident, edit=True)
    if body.get("operatorConfirmed") is not True:
        raise ValidationError("请由校验人员勾选电子确认后提交")
    with db.transaction():
        row = owner(db, actor, ident, edit=True); check_version(row, body)
        before = detail(db, actor, ident)
        result = recalculate(db, ident); ensure_ready(result); verify_video(db, row)
        stamp = now_iso(); kind = "resubmit" if model.had_submission(db, ident) else "submit"
        model.update(db, "verification", ident, dict(status="pending_review", submitted_at=stamp, submitted_by=actor["id"],
            operator_signed_at=stamp, operator_signature_json=signature(actor, people.find_by_id(db, row["operator_id"])), reviewer_id=None, reviewed_at=None, reviewed_by=None,
            reviewer_signed_at=None, reviewer_signature_json=None, reject_reason=None, version_no=row["version_no"]+1, updated_at=stamp))
        after = detail(db, actor, ident)
        note = str(body.get("reason") or "").strip()[:2000]
        model.version(db, model.find(db, ident), actor, before, after, note or "校验人员电子确认并提交复核", kind)
        audit.record(db, action="submit", actor=actor, target_type="verification", target_id=ident, before=before, after=after, detail="提交复核"+("："+note if note else ""))
        return detail(db, actor, ident)


def review(db, actor, ident, body):
    reviewer(actor, owner(db, actor, ident))
    decision = body.get("decision")
    if decision not in ("confirm", "reject"):
        raise ValidationError("复核操作无效")
    reason = str(body.get("reason") or "").strip()[:2000]
    if decision == "reject" and not reason:
        raise ValidationError("退回原因必须填写")
    if body.get("reviewerConfirmed") is not True:
        raise ValidationError("请勾选复核操作电子确认")
    with db.transaction():
        row = owner(db, actor, ident); check_version(row, body)
        if row["status"] != "pending_review":
            raise ConflictError("只有待复核记录可确认或退回；记录可能已被修改或处理")
        before = detail(db, actor, ident); stamp = now_iso()
        if decision == "confirm":
            result = recalculate(db, ident); ensure_ready(result); verify_video(db, row)
        values = dict(status="confirmed" if decision == "confirm" else "rejected", version_no=row["version_no"]+1,
            reviewer_id=actor["id"], reviewed_by=actor["id"], reviewed_at=stamp, updated_at=stamp,
            reject_reason=reason if decision == "reject" else None,
            reviewer_signed_at=stamp if decision == "confirm" else None,
            reviewer_signature_json=signature(actor) if decision == "confirm" else None,
            locked_at=stamp if decision == "confirm" else None)
        model.update(db, "verification", ident, values)
        after = detail(db, actor, ident)
        model.version(db, model.find(db, ident), actor, before, after, reason or "复核确认并锁定", decision)
        audit.record(db, action="review", actor=actor, target_type="verification", target_id=ident, before=before, after=after, detail=reason or "复核确认锁定")
        return detail(db, actor, ident)


def request_identity(db, actor, ident, body):
    owner(db, actor, ident, edit=True)
    with db.transaction():
        row = owner(db, actor, ident, edit=True); check_version(row, body)
        result = assess(db, row)
        if not result["identityReview"]["required"]:
            raise ValidationError("当前没有需要授权的人员/设备差异")
        if not (row.get("identity_note") or "").strip():
            raise ValidationError("请先保存人员/设备差异核实说明")
        stamp = now_iso()
        model.update(db, "verification", ident, dict(identity_review_requested_at=stamp, version_no=row["version_no"]+1, updated_at=stamp))
        after = detail(db, actor, ident)
        model.version(db, model.find(db, ident), actor, None, after, "申请人员/设备差异核实")
        audit.record(db, action="review", actor=actor, target_type="verification", target_id=ident, detail="申请人员/设备差异核实")
        return detail(db, actor, ident)


def authorize_identity(db, actor, ident, body):
    reviewer(actor, owner(db, actor, ident))
    reason = str(body.get("reason") or "").strip()[:2000]
    decision = body.get("decision", "approve")
    if decision not in ("approve", "reject"):
        raise ValidationError("差异核实操作无效")
    if not reason or body.get("reviewerConfirmed") is not True:
        raise ValidationError("请填写核实结论并勾选电子确认")
    with db.transaction():
        row = owner(db, actor, ident); check_version(row, body)
        if row["status"] not in ("draft", "rejected") or not row["identity_review_requested_at"]:
            raise ConflictError("该记录当前没有待处理的差异核实申请")
        result = assess(db, row); stamp = now_iso()
        model.update(db, "verification", ident, dict(identity_authorized_by=actor["id"] if decision == "approve" else None,
            identity_authorized_at=stamp if decision == "approve" else None,
            identity_authorization_reason=reason, identity_authorization_fingerprint=result["identityReview"]["fingerprint"] if decision == "approve" else None,
            identity_review_requested_at=None, version_no=row["version_no"]+1, updated_at=stamp))
        recalculate(db, ident); after = detail(db, actor, ident)
        label = "差异核实授权：" if decision == "approve" else "差异核实退回："
        model.version(db, model.find(db, ident), actor, None, after, label+reason)
        audit.record(db, action="review", actor=actor, target_type="verification", target_id=ident, detail=label+reason)
        return detail(db, actor, ident)


def request_correction(db, actor, ident, body):
    original = owner(db, actor, ident)
    if actor["id"] != original["created_by"] or actor["role"] != "operator":
        raise ForbiddenError("仅原记录的建档校验人员可发起更正申请")
    reason = str(body.get("reason") or "").strip()[:2000]
    if not reason:
        raise ValidationError("请填写受控更正申请原因")
    with db.transaction():
        row = owner(db, actor, ident); check_version(row, body)
        if row["status"] != "confirmed":
            raise ConflictError("仅已确认记录需要受控更正")
        if any(c["status"] == "pending" for c in model.corrections(db, ident)):
            raise ConflictError("该记录已有待处理的更正申请")
        if model.related(db, ident):
            raise ConflictError("该记录已有更正版本，请进入关联版本继续处理")
        cid = new_id()
        model.insert(db, "verification_correction", dict(id=cid, verification_id=ident, requested_by=actor["id"],
            requested_at=now_iso(), reason=reason, status="pending", source_version=row["version_no"]))
        model.version(db, row, actor, None, {"correctionId": cid}, "申请受控更正："+reason, "correct")
        audit.record(db, action="controlled_correction", actor=actor, target_type="verification", target_id=ident, detail="申请受控更正："+reason)
        return detail(db, actor, ident)


def clone_correction(db, source, actor, correction):
    ident, stamp = new_id(), now_iso()
    row = {**source, "id": ident, "record_no": "V"+stamp[:19].replace("-", "").replace(":", "").replace("T", "")+ident[:8],
           "status": "draft", "version_no": 1, "corrects_id": source["id"], "created_at": stamp, "updated_at": stamp}
    for key in ("reviewer_id", "submitted_at", "submitted_by", "reviewed_at", "reviewed_by", "reject_reason", "locked_at",
                "operator_signed_at", "reviewer_signed_at", "operator_signature_json", "reviewer_signature_json", "evaluation_json", "identity_review_requested_at"):
        row[key] = None
    model.insert(db, "verification", row)
    snap = model.snapshot(db, source["config_snapshot_id"])
    if snap:
        sid = new_id(); values = {k: v for k, v in snap.items() if k not in ("ranges", "weights")}
        model.insert(db, "config_snapshot", {**values, "id": sid, "verification_id": ident, "version_no": 1})
        for table, children in (("config_snapshot_range", snap["ranges"]), ("config_snapshot_weight", snap["weights"])):
            for child in children:
                model.insert(db, table, {**child, "id": new_id(), "snapshot_id": sid})
        model.update(db, "verification", ident, {"config_snapshot_id": sid})
    for m in model.measurements(db, source["id"]):
        evidence = m.pop("evidence")
        model.insert(db, "verification_measurement", {**m, "id": new_id(), "verification_id": ident, "reviewed": 0,
            "needs_review": 1, "judgement": "undetermined", "evidence_json": json.dumps(evidence, ensure_ascii=False)})
    extra = model.extra(db, source["id"])
    model.insert(db, "verification_extra", {**extra, "verification_id": ident})
    recalculate(db, ident)
    owner_actor = people.find_by_id(db, row["created_by"])
    model.version(db, model.find(db, ident), actor, {"sourceId": source["id"], "correctionId": correction["id"]}, detail(db, owner_actor, ident), correction["reason"], "correct")
    return ident


def decide_correction(db, actor, correction_id, body):
    correction = model.correction(db, correction_id)
    if not correction:
        raise NotFoundError("更正申请不存在")
    row = owner(db, actor, correction["verification_id"]); reviewer(actor, row)
    approve = body.get("decision") == "approve"
    reason = str(body.get("reason") or "").strip()[:2000]
    if body.get("decision") not in ("approve", "reject") or not reason or body.get("reviewerConfirmed") is not True:
        raise ValidationError("请填写更正审批意见并勾选电子确认")
    with db.transaction():
        correction = model.correction(db, correction_id)
        if correction["status"] != "pending" or correction["source_version"] != row["version_no"]:
            raise ConflictError("更正申请已经处理或原记录版本改变")
        resulting_id = None
        if approve:
            person = people.find_by_id(db, row["created_by"])
            if not person or person["status"] != "active" or person["role"] != "operator":
                raise ValidationError("原建档校验人员不可用，请先核实账户权限")
            resulting_id = clone_correction(db, row, actor, correction)
        model.update(db, "verification_correction", correction_id, dict(status="approved" if approve else "rejected",
            decided_by=actor["id"], decided_at=now_iso(), decision_note=reason, resulting_id=resulting_id))
        model.version(db, row, actor, None, {"correctionId": correction_id, "resultingId": resulting_id}, reason, "correct")
        audit.record(db, action="controlled_correction", actor=actor, target_type="verification", target_id=row["id"],
                     detail=("批准并创建更正草稿：" if approve else "驳回更正申请：")+reason, after={"resultingId": resulting_id})
        return detail(db, actor, row["id"])
