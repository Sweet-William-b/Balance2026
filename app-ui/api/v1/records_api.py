"""v1 记录查询与校验人员核对。

    GET /api/v1/records          分页查询授权记录
    GET /api/v1/records/{id}     记录详情（九次明细、快照、复核信息）

★ 协议里的状态码与内部状态不是一套：
    internal rejected ↔ protocol returned
    internal undetermined ↔ protocol null
★ 九次明细：数据库只存真实识别到的行；缺测的槽位在这里补 null + needs_review，
  不往数据库写假数据。
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from models import tasks as task_model
from services import measurement_review, verification as verification_service
from services.errors import ValidationError

from . import guard, serialize
from ..request import Request

_STATUS_TO_PROTOCOL = {
    "draft": "draft",
    "pending_review": "pending_review",
    "confirmed": "confirmed",
    "rejected": "returned",
}
_STATUS_FROM_PROTOCOL = {value: key for key, value in _STATUS_TO_PROTOCOL.items()}


def _result(value) -> str | None:
    return value if value in ("pass", "fail") else None


def _release(value) -> str | None:
    return value if value in ("usable", "unusable") else None


def _anomalies(item: dict) -> list[str]:
    codes = list(item.get("anomalies") or [])
    if item.get("needsReview"):
        codes.append("needs_review")
    if item.get("isCorrected"):
        codes.append("corrected")
    confidence = item.get("confidence")
    if confidence is not None and float(confidence) < 0.5:
        codes.append("low_confidence")
    return list(dict.fromkeys(codes))


def list_records(request: Request) -> tuple[int, dict]:
    guard.require(request, "record:read")

    page = max(1, request.q_int("page", 1) or 1)
    page_size = max(1, min(request.q_int("page_size", 20) or 20, 100))

    status_param = (request.q("record_status") or "").strip()
    statuses = None
    if status_param:
        if status_param not in _STATUS_FROM_PROTOCOL:
            raise ValidationError("record_status 取值不合法")
        statuses = [_STATUS_FROM_PROTOCOL[status_param]]

    result_param = (request.q("overall_result") or "").strip()
    results = None
    if result_param:
        if result_param in ("pass", "fail"):
            results = [result_param]
        elif result_param in ("undetermined", "none", "null"):
            results = ["undetermined"]
        else:
            raise ValidationError("overall_result 取值不合法")

    balance_id = (request.q("balance_id") or "").strip() or None
    if statuses is None:
        # App 需要看到刚生成的草稿；网页「全部记录」仍沿用服务层默认范围。
        statuses = list(_STATUS_FROM_PROTOCOL.values())
    payload = verification_service.list_records(
        request.db,
        actor=request.actor,
        statuses=statuses,
        balance_ids=[balance_id] if balance_id else None,
        since=(request.q("date_from") or "").strip() or None,
        until=(request.q("date_to") or "").strip() or None,
        results=results,
        limit=page_size,
        offset=(page - 1) * page_size,
    )

    items = []
    for row in payload["rows"]:
        items.append({
            "record_id": row["id"],
            "record_no": row["recordNo"],
            "verified_on": row["verifiedOn"],
            "balance_id": row.get("balanceId"),
            "balance_name": row.get("balanceSerial"),
            "operator": {
                "id": row.get("operatorId"),
                "name": row.get("operatorName") or row.get("operatorLogin"),
            },
            "record_status": _STATUS_TO_PROTOCOL.get(row["status"], row["status"]),
            "overall_result": _result(row.get("result")),
            "daily_release_status": _release(row.get("releaseStatus")),
            "version_no": row.get("versionNo"),
            "updated_at": row.get("updatedAt"),
        })

    return 200, {
        "items": items,
        "page": page,
        "page_size": page_size,
        "total": payload["total"],
    }


def _nominal_key(value) -> str:
    return format(Decimal(str(value)).normalize(), "f")


def _slots(record: dict, measurements: list[dict]) -> list[dict]:
    actual = {}
    for item in measurements:
        try:
            nominal = _nominal_key(item["nominalG"])
        except (InvalidOperation, TypeError):
            continue
        actual[(nominal, int(item["repeatIndex"]))] = item

    groups = []
    snapshot = record.get("snapshot") or {}
    for weight in snapshot.get("weights") or []:
        groups.append({
            "nominal": weight["nominal_g"],
            "lower": weight["lower_limit_g"],
            "upper": weight["upper_limit_g"],
            "repeats": int(weight.get("repeat_count") or 3),
        })

    if not groups:
        # 兜底：没有快照就按实际测量值反推三组
        seen = []
        for item in measurements:
            if item["nominalG"] not in seen:
                seen.append(item["nominalG"])
        for nominal in seen:
            groups.append({
                "nominal": nominal,
                "lower": measurements[0].get("lowerLimitG"),
                "upper": measurements[0].get("upperLimitG"),
                "repeats": 3,
            })

    slots: list[dict] = []
    seq = 0
    for group in groups:
        try:
            key = _nominal_key(group["nominal"])
        except (InvalidOperation, TypeError):
            continue
        for repeat in range(1, max(1, group["repeats"]) + 1):
            seq += 1
            item = actual.get((key, repeat))
            nominal_text = serialize.decimal_string(group["nominal"], 4)
            lower_text = serialize.decimal_string(group["lower"], 4)
            upper_text = serialize.decimal_string(group["upper"], 4)

            if item is None:
                slots.append({
                    "measurement_seq": seq,
                    "nominal_value_g": nominal_text,
                    "raw_value": None,
                    "raw_unit": None,
                    "normalized_value_g": None,
                    "normalized_value_g_display": None,
                    "measurement_time": None,
                    "measurement_video_offset_s": None,
                    "lower_limit_g": lower_text,
                    "upper_limit_g": upper_text,
                    "item_result": None,
                    "needs_review": True,
                    "anomalies": ["missing"],
                })
                continue

            anomalies = _anomalies(item)
            slots.append({
                "measurement_seq": seq,
                "review_seq": item["seq"],
                "nominal_value_g": nominal_text,
                "raw_value": item.get("rawDisplayValue"),
                "raw_unit": item.get("rawDisplayUnit"),
                "normalized_value_g": serialize.decimal_string(
                    item.get("normalizedG"), 4),
                "normalized_value_g_display": verification_service.format_measured_g(item.get("normalizedG")),
                "measurement_time": item.get("measuredAt"),
                "measurement_video_offset_s": serialize.decimal_string(
                    item.get("videoOffsetSec"), 3),
                "lower_limit_g": serialize.decimal_string(
                    item.get("lowerLimitG"), 4) or lower_text,
                "upper_limit_g": serialize.decimal_string(
                    item.get("upperLimitG"), 4) or upper_text,
                "item_result": _result(item.get("judgement")),
                "needs_review": bool(item.get("needsReview")),
                "prefilled": bool(item.get("isPrefilled")),
                "candidate_id": item.get("candidateId"),
                "anomalies": anomalies,
            })
    return slots


def get_record(request: Request) -> tuple[int, dict]:
    guard.require(request, "record:read")
    data = verification_service.get_record(
        request.db, request.path_param("id"), actor=request.actor)
    return _record_payload(request, data)


def _review_args(request: Request) -> dict:
    version = request.need("version_no")
    if type(version) is not int or version < 1:
        raise ValidationError("version_no 必须是正整数")
    return dict(actor=request.actor, record_id=request.path_param("id"),
                expected_version=version, client_ip=request.client_ip)


def _reason(request: Request) -> str:
    reason = request.need("reason")
    if not isinstance(reason, str) or len(reason) > 1000:
        raise ValidationError("核对依据或修正原因须为 1000 字以内的文本")
    return reason


def edit_measurements(request: Request) -> tuple[int, dict]:
    data = measurement_review.edit_measurements(
        request.db, **_review_args(request), edits=request.need("measurements"),
        reason=_reason(request))
    return _record_payload(request, data)


def set_conditions(request: Request) -> tuple[int, dict]:
    note = request.get("abnormal_note")
    if note is not None and (not isinstance(note, str) or len(note) > 1000):
        raise ValidationError("异常说明须为 1000 字以内的文本")
    data = verification_service.set_conditions(
        request.db, **_review_args(request), cleanliness=request.get("cleaning_status"),
        level_status=request.get("level_status"),
        inner_calib_result=request.get("internal_calibration_result"),
        outer_calib_result=request.get("external_calibration_result"), abnormal_note=note)
    return _record_payload(request, data)


def verify_operator(request: Request) -> tuple[int, dict]:
    data = verification_service.verify_operator_manually(
        request.db, **_review_args(request), operator_id=request.need_str("operator_id"),
        reason=_reason(request))
    return _record_payload(request, data)


def submit(request: Request) -> tuple[int, dict]:
    return _record_payload(request, verification_service.submit_record(
        request.db, **_review_args(request)))


def _record_payload(request: Request, data: dict) -> tuple[int, dict]:
    record = data["record"]
    task = task_model.by_record(request.db, record["id"])

    reviewer = record.get("reviewer") or {}
    reviewer_payload = None
    if reviewer.get("id"):
        reviewer_payload = {"id": reviewer["id"], "name": reviewer.get("name")}

    extra = record.get("extra") or {}
    actor = request.actor or {}
    own_operator = (actor.get("role") == "operator"
                    and actor.get("id") == (record.get("operator") or {}).get("id"))
    actions = []
    identity_option = None
    if own_operator and record["status"] in ("draft", "rejected", "pending_review"):
        actions.extend(("measurements", "conditions"))
        if record["status"] != "pending_review":
            actions.append("submit")
            identity_option = next((user for user in record["operatorIdentityOptions"]
                                    if user["id"] == actor["id"]), None)
            if identity_option:
                actions.append("operator-verification")
    return 200, {
        "record_id": record["id"],
        "record_no": record["recordNo"],
        "balance": {
            "id": (record.get("balance") or {}).get("id"),
            "name": (record.get("balance") or {}).get("serialNo"),
            "model": (record.get("balance") or {}).get("model"),
        },
        "weight_set": {
            "id": (record.get("weightSet") or {}).get("id"),
            "name": (record.get("weightSet") or {}).get("setNo"),
        },
        "operator": {
            "id": (record.get("operator") or {}).get("id"),
            "name": (record.get("operator") or {}).get("name"),
        },
        "department": record.get("department"),
        "verified_on": record.get("verifiedOn"),
        "record_status": _STATUS_TO_PROTOCOL.get(record["status"], record["status"]),
        "version_no": record.get("versionNo"),
        "last_updated": record.get("updatedAt"),
        "overall_result": _result(record.get("overallResult")),
        "daily_release_status": _release(record.get("releaseStatus")),
        "measurements": _slots(record, data["measurements"]),
        "cleaning_status": extra.get("cleanliness"),
        "level_status": extra.get("levelStatus"),
        "internal_calibration_result": extra.get("innerCalibResult"),
        "external_calibration_result": extra.get("outerCalibResult"),
        "remark": record.get("remark"),
        "abnormal_note": extra.get("abnormalNote"),
        "reviewer": reviewer_payload,
        "reviewed_at": record.get("reviewedAt"),
        "review_comment": record.get("rejectReason"),
        "task_id": task["id"] if task else None,
        "video_started_at": record.get("videoStartedAt"),
        "video_url": (record.get("video") or {}).get("url"),
        "review_actions": actions,
        "time_status": record.get("timeStatus"),
        "recognition_evidence": record.get("recognitionEvidence") or {},
        "collection": record.get("collection") or {},
        "operator_verification_required": (record.get("operatorIdentityStatus") == "unverified"
                                           and not record.get("operatorIdentityReview")),
        "visual_candidates": record.get("visualCandidates") or [],
        "operator_verification_option": identity_option,
        "tail_measurement_candidate": record.get("tailMeasurementCandidate"),
    }
