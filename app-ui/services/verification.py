"""校验记录的业务逻辑：生成草稿、判定、提交、复核、查询、趋势。

★ 这里**不写 SQL**（只调 models/），也**不碰 HTTP**（只抛业务异常）。
★ 三条硬规则：
    1. 九次测量必须齐全（3 组 × 3 次，BR-01）；缺失或未匹配就**不允许生成正式记录**
    2. 判定一律在应用层用 Decimal 做，边界值算合格（FR-RULE-03）
    3. 生成记录时冻结 config_snapshot —— 之后改天平清单不影响历史（SRS 4.6.3(4)）
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
import json
import re

from db import SQLiteDatabase, date_only, new_id, now_iso
from models import accounts as accounts_model
from models import balance as balance_model
from models import corrections as correction_model
from models import tasks as task_model
from models import verification as vmodel
from models import weights as weights_model
from models import evidence

from . import audit, media as media_service
from . import files as files_service
from . import templates as template_service
from . import measurement_review
from .errors import ConflictError, ForbiddenError, NotFoundError, ValidationError
from .security import has_permission

#: 默认容差（±%）。记录里以 ``config_snapshot.tolerance_pct`` 为准。
DEFAULT_TOLERANCE_PCT = Decimal("0.05")
# 自动预填的候选归组范围为 5%，独立于合格判定容差。
VISUAL_PREFILL_MAX_RELATIVE_DIFFERENCE = Decimal("0.05")

#: 允许的重复次数（BR-01）
GROUPS_REQUIRED = 3
REPEATS_REQUIRED = 3

STATUS_LABELS = {
    "draft": "草稿",
    "pending_review": "待复核",
    "confirmed": "已确认",
    "rejected": "已退回",
}
DISPLAY_STATUS_LABELS = {**STATUS_LABELS, "correction_pending": "申请更正"}

RESULT_LABELS = {
    "pass": "合格",
    "fail": "不合格",
    "undetermined": "待判定",
}

CHANGE_LABELS = {
    "create": "建立草稿",
    "edit": "编辑",
    "submit": "提交复核",
    "reject": "退回",
    "resubmit": "重新提交",
    "confirm": "复核确认",
    "correct": "受控更正",
}

TIME_STATUS_LABELS = {
    "complete": "完整时间",
    "date_only": "仅日期",
    "missing": "未识别",
    "conflict": "来源冲突",
}

_TIME_STATUS_MAP = {
    "resolved": "complete",
    "date_only": "date_only",
    "time_only": "missing",
    "missing": "missing",
    "conflict": "conflict",
}

_QUANTUM = Decimal("0.000001")


# --------------------------------------------------------------------------- #
# 判定
# --------------------------------------------------------------------------- #
def _decimal(value, label: str) -> Decimal:
    try:
        number = Decimal(str(value))
        if not number.is_finite():
            raise ValueError("non finite")
        return number
    except Exception as exc:                       # noqa: BLE001
        raise ValidationError(f"{label}不是有效数字：{value!r}") from exc


def _nominal_key(value) -> str:
    """标称值的规范化字符串键：200 / 200.0 / Decimal('200.0') 都是 "200"。"""
    return format(_decimal(value, "砝码标称值").normalize(), "f")


def limits_for(nominal_g, tolerance_pct) -> tuple[Decimal, Decimal]:
    """按 ``标称值 × (1 ± 容差%)`` 算上下限，保留 6 位小数。"""
    nominal = _decimal(nominal_g, "砝码标称值")
    tolerance = (_decimal(tolerance_pct, "容差")
                 if tolerance_pct is not None else DEFAULT_TOLERANCE_PCT)
    lower = (nominal * (Decimal(1) - tolerance / Decimal(100))).quantize(
        _QUANTUM, rounding=ROUND_HALF_UP)
    upper = (nominal * (Decimal(1) + tolerance / Decimal(100))).quantize(
        _QUANTUM, rounding=ROUND_HALF_UP)
    return lower, upper


def judge(value, lower, upper) -> str:
    """逐次判定。**等于上下限算合格**（FR-RULE-03）。"""
    if value is None:
        return "undetermined"
    measured = _decimal(value, "实测值")
    return "pass" if _decimal(lower, "下限") <= measured <= _decimal(upper, "上限") else "fail"


def format_measured_g(value) -> str | None:
    """展示库中实际保存的克数，避免定点格式化再次舍入。"""
    return format(_decimal(value, "实测值"), "f") if value is not None else None


def _overall(judgements: list[str]) -> str:
    if not judgements or any(j == "undetermined" for j in judgements):
        return "undetermined"
    return "pass" if all(j == "pass" for j in judgements) else "fail"


# --------------------------------------------------------------------------- #
# 从识别结果生成记录
# --------------------------------------------------------------------------- #
def _resolve_balance(db: SQLiteDatabase, result: dict, balance_id: str | None) -> dict:
    if balance_id:
        balance = balance_model.find_by_id(db, balance_id)
        if balance is None:
            raise NotFoundError("天平不存在")
    else:
        serial = str(result.get("balance_id") or "").strip()
        if not serial:
            raise ValidationError("没有识别到天平编号，无法生成记录；请人工核对后重试")
        balance = balance_model.find_by_serial(db, serial)
        if balance is None:
            balance = balance_model.find_by_device_serial(db, serial)
        if balance is None:
            raise ValidationError(
                f"天平 {serial} 不在天平清单里。请先由复核确认人员维护清单，"
                "再重新生成记录（FR-RULE-01）")
    if balance["status"] != "active":
        raise ValidationError("该天平已停用，不能用于新的校验记录")
    return balance


def _resolve_weight_set(db: SQLiteDatabase, weight_set_id: str | None,
                        *, default_set_id: str | None = None) -> dict:
    weight_set_id = weight_set_id or default_set_id
    if not weight_set_id:
        raise ValidationError("该天平未绑定砝码套装，请先由复核确认人员维护")
    weight_set = weights_model.find_by_id(db, weight_set_id)
    if weight_set is None:
        raise NotFoundError("砝码套装不存在")
    if weight_set["status"] != "active":
        raise ValidationError("该砝码套装已停用，不能用于新的校验记录")
    return weight_set


def _choose_range(ranges: list[dict], largest_nominal: Decimal, balance_no: str) -> dict:
    if not ranges:
        raise ValidationError(f"天平 {balance_no} 没有配置量程，无法生成记录。")
    eligible = [r for r in ranges
                if Decimal(str(r["max_value_g"])) >= largest_nominal]
    if eligible:
        return eligible[0]
    maximum = max(Decimal(str(item["max_value_g"])) for item in ranges)
    raise ValidationError(
        f"识别到天平 {balance_no}，台账最大量程为 {maximum:g} g，"
        f"本次最大标称砝码为 {largest_nominal:g} g，超过量程，未生成记录。")


def _partial_draft_weights(db, ranges, weight_set_id, default_set_id, observed, candidates):
    """只在本次证据和适用套装能确定三个砝码时补全待测槽位。"""
    matches = {}
    ambiguous = False
    for range_row in ranges:
        if weight_set_id and range_row.get("weight_set_id") not in (None, weight_set_id):
            continue
        set_id = range_row.get("weight_set_id") or weight_set_id or default_set_id
        weight_set = weights_model.find_by_id(db, set_id) if set_id else None
        if not weight_set or weight_set["status"] != "active":
            continue
        maximum = _decimal(range_row["max_value_g"], "量程")
        available = {_decimal(w["nominal_g"], "标准值") for w in weights_model.items_of(db, set_id)
                     if Decimal(str(w["nominal_g"])) <= maximum}
        if len(available) < GROUPS_REQUIRED or not observed <= available:
            continue
        weights = set(observed)
        if len(weights) < GROUPS_REQUIRED:
            for candidate in candidates:
                value = _visual_candidate_value(candidate)
                if value is None:
                    continue
                compatible = [n for n in available if abs(value - n) <= n * VISUAL_PREFILL_MAX_RELATIVE_DIFFERENCE]
                if len(compatible) == 1:
                    weights.add(compatible[0])
        if len(weights) > GROUPS_REQUIRED:
            continue
        if len(available) == GROUPS_REQUIRED:
            weights = available
        if len(weights) == GROUPS_REQUIRED:
            matches.setdefault((tuple(sorted(weights, reverse=True)), set_id), range_row)
        else:
            ambiguous = True
    if ambiguous or len(matches) > 1:
        raise ValidationError("未能从识别结果唯一确定本次使用的三个砝码，请核对录像中的标称值和砝码套装")
    if not matches:
        raise ValidationError("识别结果无法匹配适用量程和砝码套装，请核对天平台账")
    (weights, set_id), range_row = next(iter(matches.items()))
    return weights, range_row, set_id


def _measurement_row(item: dict, *, seq: int, group_index: int,
                     repeat_index: int, nominal: Decimal) -> dict:
    return {
        "seq": seq,
        "group_index": group_index,
        "repeat_index": repeat_index,
        "nominal": nominal,
        "raw_display_value": str(item.get("display_value")),
        "raw_display_unit": item.get("display_unit"),
        "decimal_places": item.get("display_decimal_places"),
        "normalized_g": Decimal(str(item.get("measured_value"))),
        "measured_at": item.get("measurement_datetime"),
        "video_offset_sec": item.get("display_reading_timestamp")
        if item.get("display_reading_timestamp") is not None
        else item.get("timestamp"),
        "confidence": item.get("confidence"),
    }


def _normalise_measurements(
    result: dict,
    *,
    allow_incomplete: bool = False,
) -> list[dict]:
    """把 result.json 的 measurements 整理成待入库记录。

    ``allow_incomplete=False``（网页手工生成记录）：九次不齐/单位不明直接拒绝。
    ``allow_incomplete=True``（任务流程）：只保留识别成功的行；缺的行由 v1 详情
    按配置补 null，数据库不伪造数据。
    """
    raw_items = result.get("measurements") or []
    if not raw_items and not allow_incomplete:
        raise ValidationError("识别结果里没有测量明细，无法生成记录")

    problems: list[str] = []
    matched: list[dict] = []
    for position, item in enumerate(raw_items, start=1):
        if item.get("status") != "matched":
            problems.append(f"第 {position} 条未匹配到稳定读数")
            continue
        if item.get("measured_value") is None:
            problems.append(f"第 {position} 条没有实测值")
            continue
        display = item.get("display_value")
        if display is None or display == "":
            problems.append(f"第 {position} 条没有原始示值")
            continue
        if item.get("display_unit") not in ("g", "mg"):
            problems.append(f"第 {position} 条的单位无法识别")
            continue
        matched.append(item)

    if problems and not allow_incomplete:
        raise ValidationError("识别结果不完整，不能生成记录：" + "；".join(problems))

    groups: list[dict] = []
    by_nominal: dict[str, dict] = {}
    for item in matched:
        nominal = _decimal(item.get("standard_value_g"), "标准值")
        key = _nominal_key(nominal)
        if key not in by_nominal:
            by_nominal[key] = {"nominal": nominal, "items": []}
            groups.append(by_nominal[key])
        by_nominal[key]["items"].append(item)

    if allow_incomplete:
        ordered = sorted(by_nominal.values(), key=lambda group: group["nominal"], reverse=True)
        rows: list[dict] = []
        seq = 0
        for group_index, group in enumerate(ordered, start=1):
            for repeat_index, item in enumerate(group["items"], start=1):
                seq = (group_index - 1) * REPEATS_REQUIRED + repeat_index
                rows.append(_measurement_row(
                    item, seq=seq, group_index=group_index,
                    repeat_index=repeat_index, nominal=group["nominal"]))
        return rows

    if len(groups) != GROUPS_REQUIRED:
        raise ValidationError(
            f"砝码组数不对：应为 {GROUPS_REQUIRED} 组，实际 {len(groups)} 组")
    for group in groups:
        if len(group["items"]) != REPEATS_REQUIRED:
            raise ValidationError(
                f"砝码 {group['nominal']} g 的重复次数不对："
                f"应为 {REPEATS_REQUIRED} 次，实际 {len(group['items'])} 次")

    rows = []
    seq = 0
    for group_index, group in enumerate(groups, start=1):
        for repeat_index, item in enumerate(group["items"], start=1):
            seq += 1
            rows.append(_measurement_row(
                item, seq=seq, group_index=group_index,
                repeat_index=repeat_index, nominal=group["nominal"]))
    return rows


def _next_record_no(db: SQLiteDatabase, verified_on: str) -> str:
    prefix = "R-" + verified_on.replace("-", "") + "-"
    last = vmodel.last_record_no(db, prefix)
    if last:
        tail = last.rsplit("-", 1)[-1]
        serial = int(tail) + 1 if tail.isdigit() else 1
    else:
        serial = 1
    return f"{prefix}{serial:03d}"


def _check_date(value: str) -> str:
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError as exc:
        raise ValidationError(f"校验日期格式应为 YYYY-MM-DD：{value}") from exc
    return value


def _parse_start_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValidationError(
            f"video_start_time 不是合法的 ISO 8601 时间：{value}") from exc
    if moment.tzinfo is None:
        raise ValidationError("video_start_time 必须带时区，例如 2026-10-24T14:30:05+08:00")
    return moment


def create_from_run(
    db: SQLiteDatabase,
    *,
    actor: dict | None,
    result: dict,
    video: str | None = None,
    video_info: dict | None = None,
    balance_id: str | None = None,
    weight_set_id: str | None = None,
    department: str | None = None,
    verified_on: str | None = None,
    remark: str | None = None,
    client_ip: str | None = None,
    video_start_time: str | None = None,
    allow_incomplete: bool = False,
    video_file_id: str | None = None,
    task_id: str | None = None,
    source: str | None = None,
    collection_context: dict | None = None,
    operator_identity_status: str | None = None,
    video_operator_no: str | None = None,
) -> dict:
    """从一次已完成的识别结果生成 **草稿** 记录。

    ``allow_incomplete=True`` 用于手机任务：识别不齐也生成草稿（只存真实行），
    由 v1 详情补 null 给 App；网页手工生成记录仍要求九次齐全。

    判定、快照、记录号全部在这里完成；提交是单独一步（见 :func:`submit_record`）。
    """
    actor = actor or {}
    if not actor.get("id"):
        raise ForbiddenError("请先登录")

    balance = _resolve_balance(db, result, balance_id)
    department = department or balance.get("department")
    template_snapshot = template_service.snapshot_for_balance(db, balance["id"])
    if operator_identity_status is None:
        operator_identity_status = result.get("operator_identity_status")
    if video_operator_no is None:
        video_operator_no = result.get("video_operator_no")

    rows = _normalise_measurements(result, allow_incomplete=allow_incomplete)

    used: list[Decimal] = []
    used_keys: set[str] = set()
    for row in rows:
        key = _nominal_key(row["nominal"])
        if key not in used_keys:
            used_keys.add(key)
            used.append(row["nominal"])

    ranges = balance_model.ranges_of(db, balance["id"])
    selected_range = None
    candidates = result.get("visual_candidates") or []
    if allow_incomplete and len(used) < GROUPS_REQUIRED and (rows or candidates):
        observed = set(used)
        observed.update(_decimal(item["standard_value_g"], "标准值")
                        for item in result.get("measurements") or []
                        if item.get("standard_value_g") is not None)
        weights, selected_range, weight_set_id = _partial_draft_weights(
            db, ranges, weight_set_id, balance.get("default_weight_set_id"), observed, candidates)
        used = list(weights)
        used_keys = {_nominal_key(n) for n in used}
        positions = {nominal: index for index, nominal in enumerate(used, 1)}
        for row in rows:
            row["group_index"] = positions[row["nominal"]]
            row["seq"] = (row["group_index"] - 1) * REPEATS_REQUIRED + row["repeat_index"]
    if not rows and not used:
        raise ValidationError(
            "视频中没有可用的称量读数或稳定屏显候选，未生成草稿。")
    if len(used) != GROUPS_REQUIRED:
        raise ValidationError(
            f"一次校验必须识别到 {GROUPS_REQUIRED} 个不同的标准砝码组，"
            f"实际 {len(used)} 组")
    if selected_range is None:
        selected_range = _choose_range(ranges, max(used), balance["serial_no"])
    weight_set = _resolve_weight_set(
        db, weight_set_id, default_set_id=selected_range.get("weight_set_id") or balance.get("default_weight_set_id"))
    nominals = [item["nominal_g"] for item in weights_model.items_of(db, weight_set["id"])]
    if not used_keys.issubset({_nominal_key(n) for n in nominals}):
        missing = used_keys - {_nominal_key(n) for n in nominals}
        weights = "、".join(f"{value} g" for value in sorted(missing, key=Decimal, reverse=True))
        raise ValidationError(f"识别到的 {weights} 不在天平 {balance['serial_no']} 的砝码套装 {weight_set['set_no']} 中，未生成记录。")

    if allow_incomplete:
        for row in rows:
            if row["repeat_index"] > REPEATS_REQUIRED:
                raise ValidationError(
                    f"砝码 {row['nominal']} g 的重复次数超过 "
                    f"{REPEATS_REQUIRED} 次")
    else:
        counts: dict[str, int] = {}
        for row in rows:
            key = _nominal_key(row["nominal"])
            counts[key] = counts.get(key, 0) + 1
        if any(count != REPEATS_REQUIRED for count in counts.values()):
            raise ValidationError(
                f"每组砝码必须连续测量 {REPEATS_REQUIRED} 次")

    if selected_range.get("weight_set_id") and selected_range["weight_set_id"] != weight_set["id"]:
        raise ValidationError("砝码套装与适用量程配置不匹配")
    tolerance_pct = selected_range.get("tolerance_pct")

    for row in rows:
        lower, upper = limits_for(row["nominal"], tolerance_pct)
        row["lower_limit_g"] = lower
        row["upper_limit_g"] = upper
        row["judgement"] = judge(row["normalized_g"], lower, upper)
    if allow_incomplete and len(rows) != GROUPS_REQUIRED * REPEATS_REQUIRED:
        overall = None
    else:
        overall = _overall([row["judgement"] for row in rows])

    start_at = _parse_start_time(video_start_time)
    time_origin = result.get("time_origin") or {}
    time_status = ("complete" if start_at else
                   _TIME_STATUS_MAP.get(time_origin.get("status") or "missing",
                                        "missing"))
    if start_at is not None:
        verified_on = start_at.date().isoformat()
    else:
        verified_on = _check_date(
            verified_on or time_origin.get("calendar_date") or date_only())
    department = (department or balance.get("department") or "").strip() or None
    remark = (remark or "无").strip()[:255] or "无"

    if start_at is not None:
        for row in rows:
            if row.get("video_offset_sec") is None:
                continue
            row["measured_at"] = (
                start_at + timedelta(seconds=float(row["video_offset_sec"]))
            ).isoformat(timespec="seconds")

    with db.transaction():
        record_no = _next_record_no(db, verified_on)
        verification_id = new_id()

        if video_file_id is None and video:
            path = Path(video)
            archived = files_service.archive_video(db, path)
            video_file_id = vmodel.insert_file(
                db, file_id=new_id(), kind="video",
                abs_path=archived["abs_path"], rel_path=archived["rel_path"],
                size_bytes=archived["sizeBytes"], mime=archived["mime"],
                verification_id=verification_id, notes="导入的校验视频")

        vmodel.insert(
            db,
            verification_id=verification_id,
            record_no=record_no,
            status="draft",
            version_no=1,
            balance_id=balance["id"],
            weight_set_id=weight_set["id"],
            department=department,
            operator_id=actor["id"],
            video_file_id=video_file_id,
            video_started_at=(start_at.isoformat(timespec="seconds")
                              if start_at else time_origin.get("video_start")),
            verified_on=verified_on,
            time_status=time_status,
            overall_result=overall,
            remark=remark,
            operator_identity_status=operator_identity_status,
            video_operator_no=video_operator_no,
            template_id=template_snapshot["templateId"],
            template_version=template_snapshot["templateVersion"],
            template_snapshot=json.dumps(
                template_snapshot["schema"], ensure_ascii=False,
                separators=(",", ":")),
            created_at=now_iso(),
            created_by=actor["id"],
        )
        if video_file_id:
            # 任务流程里文件先落库（file_object 的 verification_id 还是空的）
            vmodel.attach_file(db, video_file_id, verification_id)

        for row in rows:
            vmodel.insert_measurement(
                db,
                measurement_id=new_id(),
                verification_id=verification_id,
                seq=row["seq"],
                group_index=row["group_index"],
                repeat_index=row["repeat_index"],
                nominal_g=float(row["nominal"]),
                raw_display_value=row["raw_display_value"],
                raw_display_unit=row["raw_display_unit"],
                decimal_places=row["decimal_places"],
                normalized_g=float(row["normalized_g"]),
                lower_limit_g=float(row["lower_limit_g"]),
                upper_limit_g=float(row["upper_limit_g"]),
                judgement=row["judgement"],
                measured_at=row["measured_at"],
                video_offset_sec=row["video_offset_sec"],
                confidence=row["confidence"],
            )

        snapshot_id = new_id()
        range_evidence = []
        for configured_range in ranges:
            range_evidence.append({
                "max_g": configured_range["max_value_g"],
                "division_mg": configured_range["division_mg"],
                "nominals_g": [item["nominal_g"] for item in
                               balance_model.range_used_weights_of(db, configured_range["id"])],
            })
        frame_evidence = [
            {key: item.get(key) for key in (
                "display_reading_timestamp", "timestamp", "display_raw_ocr",
                "display_unit_source", "stable_start", "stable_end",
                "display_duration_seconds", "stability_mode",
            )}
            for item in result.get("measurements") or []
            if item.get("status") == "matched"
        ]
        recognition = {
            "recognition_mode": result.get("recognition_mode"),
            "warnings": result.get("warnings") or [],
            "unconfirmed_tail": result.get("unconfirmed_tail"),
        }
        if result.get("visual_weighings"):
            recognition["visual_weighings"] = result["visual_weighings"]
        screen_reviews = [
            {**item["screen_review"], "standard_value_g": item.get("standard_value_g"),
             "measurement_index": item.get("measurement_index")}
            for item in result.get("measurements") or [] if item.get("screen_review")
        ]
        if screen_reviews:
            recognition["screen_reviews"] = screen_reviews
        evidence.set_context(db, verification_id, {
            "balance": balance, "weightSet": weight_set,
            "operator": {"id": actor["id"], "name": actor.get("display_name") or actor.get("name") or actor.get("login_name")},
            "department": department,
            "recognition": recognition,
            "measurementObservations": {"range_evidence": range_evidence,
                                        "frame_evidence": frame_evidence,
                                        "stability_marker": balance.get("stability_marker")},
            "collection": collection_context or {},
        }, result.get("visual_candidates") or [])
        evidence.capture_originals(db, verification_id)
        vmodel.insert_snapshot(
            db,
            snapshot_id=snapshot_id,
            verification_id=verification_id,
            balance_serial_no=balance["serial_no"],
            balance_model=balance.get("model"),
            range_index=selected_range.get("range_index"),
            max_value_g=selected_range.get("max_value_g"),
            division_mg=selected_range.get("division_mg"),
            tolerance_pct=tolerance_pct,
            rule_version=balance.get("rule_version"),
            weight_set_no=weight_set["set_no"],
            captured_at=now_iso(),
        )
        if allow_incomplete:
            # 包括待补录组，只冻结本次配置的三组（套装可能还有其他砝码）。
            for nominal in used:
                lower, upper = limits_for(nominal, tolerance_pct)
                vmodel.insert_snapshot_weight(
                    db,
                    weight_id=new_id(),
                    snapshot_id=snapshot_id,
                    nominal_g=float(nominal),
                    lower_limit_g=float(lower),
                    upper_limit_g=float(upper),
                    repeat_count=REPEATS_REQUIRED,
                )
        else:
            for group in _group_rows(rows):
                first = group["items"][0]
                vmodel.insert_snapshot_weight(
                    db,
                    weight_id=new_id(),
                    snapshot_id=snapshot_id,
                    nominal_g=float(first["nominal"]),
                    lower_limit_g=float(first["lower_limit_g"]),
                    upper_limit_g=float(first["upper_limit_g"]),
                    repeat_count=len(group["items"]),
                )

        vmodel.insert_version(
            db,
            version_id=new_id(),
            verification_id=verification_id,
            version_no=1,
            change_type="create",
            changed_at=now_iso(),
            changed_by=actor["id"],
            after_value=f"status=draft;record_no={record_no};overall={overall}",
        )
        audit.record(
            db, action="import", actor=actor, target_type="verification",
            target_id=verification_id,
            after={"record_no": record_no, "balance": balance["serial_no"],
                   "weight_set": weight_set["set_no"], "overall": overall,
                   "recognized_balance": result.get("balance_id"),
                   "recognized_operator": result.get("operator_id"),
                   "task_id": task_id, "source": source,
                   "complete": len(rows) == GROUPS_REQUIRED * REPEATS_REQUIRED},
            detail=f"从识别结果生成校验记录 {record_no}",
            client_ip=client_ip,
        )

    return get_record(db, verification_id, actor=actor)


def _group_rows(rows: list[dict]) -> list[dict]:
    groups: list[dict] = []
    for row in rows:
        if not groups or groups[-1]["group_index"] != row["group_index"]:
            groups.append({"group_index": row["group_index"], "items": []})
        groups[-1]["items"].append(row)
    return groups


# --------------------------------------------------------------------------- #
# 提交 / 确认 / 退回
# --------------------------------------------------------------------------- #
def _require_owner(actor: dict, record: dict) -> None:
    if record.get("operator_id") != (actor or {}).get("id"):
        raise ForbiddenError("只能提交自己的校验记录")


#: 使用前条件的取值。NA 表示“本次不适用”。
CONDITION_VALUES = {
    "cleanliness": ("ok", "abnormal"),
    "level_status": ("ok", "abnormal"),
    "inner_calib_result": ("pass", "fail", "na"),
    "outer_calib_result": ("pass", "fail", "na"),
}


def _condition(value, name: str) -> str | None:
    if value is None:
        return None
    text = str(value).strip().lower()
    if not text:
        return None
    if text not in CONDITION_VALUES[name]:
        raise ValidationError(f"{name} 取值不合法：{value}")
    return text


def compute_release_status(extra: dict | None, overall_result: str | None) -> str | None:
    """九次测量和使用前条件均通过才允许放行。"""
    if overall_result == "fail":
        return "unusable"
    if not extra:
        return None
    cleanliness = extra.get("cleanliness")
    level = extra.get("level_status")
    inner = extra.get("inner_calib_result")
    outer = extra.get("outer_calib_result")
    if not all((cleanliness, level, inner, outer)):
        return None
    if cleanliness != "ok" or level != "ok":
        return "unusable"
    if inner not in ("pass", "na") or outer != "pass":
        return "unusable"
    return "usable" if overall_result == "pass" else None


def set_conditions(
    db: SQLiteDatabase,
    *,
    actor: dict | None,
    record_id: str,
    cleanliness,
    level_status,
    inner_calib_result,
    outer_calib_result,
    abnormal_note: str | None = None,
    expected_version: int | None = None,
    client_ip: str | None = None,
) -> dict:
    """更新使用前条件，版本化写入并重算放行状态。"""
    actor = actor or {}
    with db.transaction():
        record = vmodel.find(db, record_id)
        if record is None:
            raise NotFoundError("记录不存在")
        owner = record.get("operator_id") == actor.get("id")
        status = record["status"]
        operator_edit = owner and actor.get("role") == "operator"
        reviewer_edit = has_permission(actor.get("role", ""), "verification.confirm")
        if expected_version is not None:
            if not operator_edit:
                raise ForbiddenError("只能核对本人的记录")
            if expected_version != record["version_no"] or status not in ("draft", "rejected", "pending_review"):
                raise ConflictError("记录已更新，请刷新后重新核对")
        elif not ((owner and status in ("draft", "rejected")) or
                  (reviewer_edit and status == "pending_review")):
            raise ForbiddenError("当前状态或角色不能修改使用前条件")

        values = {
            "cleanliness": _condition(cleanliness, "cleanliness"),
            "level_status": _condition(level_status, "level_status"),
            "inner_calib_result": _condition(inner_calib_result, "inner_calib_result"),
            "outer_calib_result": _condition(outer_calib_result, "outer_calib_result"),
            "abnormal_note": (abnormal_note or "").strip()[:1000] or None,
        }
        measurement_review.require_conditions(values, vmodel.measurements_of(db, record_id))
        extra = vmodel.extra_of(db, record_id) or {}
        before = {key: extra.get(key) for key in values}
        if before != values:
            release = compute_release_status(values, record.get("overall_result"))
            version = record["version_no"]
            at = now_iso()
            if not evidence.claim_version(db, record_id, version, status):
                raise ConflictError("记录已更新，请刷新后重新核对")
            if expected_version is not None and status == "pending_review":
                evidence.recall_for_edit(db, record_id)
            vmodel.upsert_extra(db, record_id, **values, at=at, by=actor.get("id"))
            vmodel.set_release_status(db, record_id, release)
            after = {**values, "release_status": release}
            vmodel.insert_version(
                db, version_id=new_id(), verification_id=record_id,
                version_no=version + 1, change_type="edit", changed_at=at,
                changed_by=actor.get("id"), reason="更新使用前条件",
                before_value=json.dumps(before, ensure_ascii=False),
                after_value=json.dumps(after, ensure_ascii=False),
            )
            audit.record(
                db, action="correct", actor=actor, target_type="verification",
                target_id=record_id, before=before, after=after,
                detail=f"更新使用前条件：{record['record_no']}", client_ip=client_ip,
            )
    return get_record(db, record_id, actor=actor)


# --------------------------------------------------------------------------- #
# 受控更正：确认后不能直接改，检测人员申请，复核人员批准/拒绝
# --------------------------------------------------------------------------- #
CORRECTION_FIELDS = {
    "measurements",
    "remark",
    "cleanliness",
    "levelStatus",
    "innerCalibResult",
    "outerCalibResult",
    "abnormalNote",
}


def _correction_payload(row: dict) -> dict:
    payload = dict(row)
    try:
        payload["changes"] = json.loads(row.get("proposed_changes") or "{}")
    except (TypeError, ValueError):
        payload["changes"] = {}
    return payload


def _validate_changes(changes: dict) -> dict:
    if not isinstance(changes, dict) or not changes:
        raise ValidationError("更正申请至少要填写一项修改内容")
    unknown = set(changes) - CORRECTION_FIELDS
    if unknown:
        raise ValidationError("不允许更正字段：" + "、".join(sorted(unknown)))

    cleaned: dict = {}
    if "measurements" in changes:
        if not isinstance(changes["measurements"], list) or not changes["measurements"]:
            raise ValidationError("测量更正必须包含测量明细")
        cleaned["measurements"] = changes["measurements"]
    if "remark" in changes:
        remark = str(changes.get("remark") or "").strip()
        if not remark:
            raise ValidationError("备注不能为空")
        cleaned["remark"] = remark[:255]
    for key in ("cleanliness", "levelStatus", "innerCalibResult", "outerCalibResult"):
        if key in changes:
            cleaned[key] = _condition(changes.get(key), {
                "cleanliness": "cleanliness",
                "levelStatus": "level_status",
                "innerCalibResult": "inner_calib_result",
                "outerCalibResult": "outer_calib_result",
            }[key])
    if "abnormalNote" in changes:
        cleaned["abnormalNote"] = str(changes.get("abnormalNote") or "").strip()[:1000]
    if not cleaned:
        raise ValidationError("更正申请至少要填写一项修改内容")
    return cleaned


def request_correction(
    db: SQLiteDatabase,
    *,
    actor: dict | None,
    record_id: str,
    reason: str,
    changes: dict,
    expected_version: int | None = None,
    client_ip: str | None = None,
) -> dict:
    actor = actor or {}
    record = vmodel.find(db, record_id)
    if record is None:
        raise NotFoundError("记录不存在")
    if record.get("operator_id") != actor.get("id"):
        raise ForbiddenError("只能对本人的记录申请更正")
    if record["status"] != "confirmed":
        raise ConflictError("只有已确认记录才能申请受控更正")
    if expected_version is not None and expected_version != record["version_no"]:
        raise ConflictError("记录已更新，请刷新后重新申请")
    if correction_model.pending_for_record(db, record_id) is not None:
        raise ConflictError("这条记录已有待审批的更正申请")

    reason_text = (reason or "").strip()
    if not reason_text:
        raise ValidationError("更正原因不能为空")
    cleaned = _validate_changes(changes or {})
    if "measurements" in cleaned:
        measurement_review.clean_edits(db, record, cleaned["measurements"], actor, reason_text)
    cleaned["_baseVersion"] = record["version_no"]

    correction_id = new_id()
    at = now_iso()
    with db.transaction():
        correction_model.insert(
            db, correction_id=correction_id, verification_id=record_id,
            requested_by=actor["id"], requested_at=at,
            reason=reason_text[:1000],
            proposed_changes=json.dumps(cleaned, ensure_ascii=False),
        )
        audit.record(
            db, action="controlled_correction", actor=actor,
            target_type="verification", target_id=record_id,
            after={"correction_id": correction_id, "changes": cleaned},
            detail=f"申请受控更正：{record['record_no']}",
            client_ip=client_ip,
        )
    return _correction_payload(correction_model.find(db, correction_id))


def list_corrections(
    db: SQLiteDatabase,
    *,
    actor: dict | None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict:
    actor = actor or {}
    if not has_permission(actor.get("role", ""), "correction.approve"):
        raise ForbiddenError("没有更正审批权限")
    rows = correction_model.list_corrections(
        db, status=status, limit=limit, offset=offset)
    total = correction_model.count(db, status=status)
    return {"items": [_correction_payload(row) for row in rows],
            "total": total, "limit": limit, "offset": offset}


def decide_correction(
    db: SQLiteDatabase,
    *,
    actor: dict | None,
    correction_id: str,
    approve: bool,
    note: str | None = None,
    client_ip: str | None = None,
) -> dict:
    actor = actor or {}
    if not has_permission(actor.get("role", ""), "correction.approve"):
        raise ForbiddenError("没有更正审批权限")
    correction = correction_model.find(db, correction_id)
    if correction is None:
        raise NotFoundError("更正申请不存在")
    if correction["status"] != "pending":
        raise ConflictError("这条更正申请已经处理过")

    record_id = correction["verification_id"]
    record = vmodel.find(db, record_id)
    if record is None:
        raise NotFoundError("记录不存在")
    if record["status"] != "confirmed":
        raise ConflictError("记录已不处于已确认状态，不能更正")

    at = now_iso()
    note_text = (note or "").strip()[:1000] or None
    if not approve:
        with db.transaction():
            correction_model.mark_decided(
                db, correction_id, status="rejected",
                decided_by=actor["id"], decided_at=at, decision_note=note_text)
            audit.record(
                db, action="controlled_correction", actor=actor,
                target_type="verification", target_id=record_id,
                after={"correction_id": correction_id, "decision": "rejected"},
                detail=f"拒绝受控更正：{record['record_no']}",
                client_ip=client_ip,
            )
        return _correction_payload(correction_model.find(db, correction_id))

    changes = _correction_payload(correction)["changes"]
    if changes.get("_baseVersion", record["version_no"]) != record["version_no"]:
        raise ConflictError("申请后记录版本已变化，请重新申请")
    before = {
        "remark": record.get("remark"),
        "extra": vmodel.extra_of(db, record_id),
        "release_status": record.get("release_status"),
        "version_no": record["version_no"],
    }
    version_no = int(record["version_no"]) + 1

    with db.transaction():
        # 正式旧版本在任何更正前保留完整数据，历史 PDF 可绑定该版本。
        if vmodel.find(db, record_id)["version_no"] != record["version_no"]:
            raise ConflictError("记录已更新，请重新申请更正")
        evidence.save_revision(db, record_id, record["version_no"], get_record(db, record_id, actor=actor))
        if "remark" in changes:
            vmodel.set_remark(db, record_id, changes["remark"], version_no=version_no)
        else:
            vmodel.bump_version(db, record_id, version_no)

        condition_keys = ("cleanliness", "levelStatus",
                          "innerCalibResult", "outerCalibResult")
        if any(key in changes for key in condition_keys + ("abnormalNote",)):
            extra = vmodel.extra_of(db, record_id) or {}
            values = {
                "cleanliness": changes.get("cleanliness", extra.get("cleanliness")),
                "level_status": changes.get("levelStatus", extra.get("level_status")),
                "inner_calib_result": changes.get(
                    "innerCalibResult", extra.get("inner_calib_result")),
                "outer_calib_result": changes.get(
                    "outerCalibResult", extra.get("outer_calib_result")),
                "abnormal_note": changes.get(
                    "abnormalNote", extra.get("abnormal_note")),
            }
            vmodel.upsert_extra(
                db, record_id, **values, at=at, by=actor["id"])

        if "measurements" in changes:
            cleaned = measurement_review.clean_edits(db, record, changes["measurements"], actor, correction["reason"])
            measurement_review.apply_edits(db, record, cleaned)
        measurement_review.validate_record(db, vmodel.find(db, record_id))
        result = vmodel.find(db, record_id)["overall_result"]
        vmodel.set_release_status(db, record_id, compute_release_status(vmodel.extra_of(db, record_id), result))

        vmodel.insert_version(
            db,
            version_id=new_id(), verification_id=record_id,
            version_no=version_no, change_type="correct",
            changed_at=at, changed_by=actor["id"],
            reason=note_text or correction["reason"],
            before_value=json.dumps(before, ensure_ascii=False, default=str),
            after_value=json.dumps(changes, ensure_ascii=False),
        )
        correction_model.mark_decided(
            db, correction_id, status="approved",
            decided_by=actor["id"], decided_at=at, decision_note=note_text)
        audit.record(
            db, action="controlled_correction", actor=actor,
            target_type="verification", target_id=record_id,
            after={"correction_id": correction_id, "decision": "approved",
                   "changes": changes, "version_no": version_no},
            detail=f"批准受控更正：{record['record_no']}",
            client_ip=client_ip,
        )
        evidence.save_revision(db, record_id, version_no, get_record(db, record_id, actor=actor))
    return get_record(db, record_id, actor=actor)


def update_record_remark(
    db: SQLiteDatabase,
    *,
    actor: dict | None,
    record_id: str,
    remark: str | None,
    client_ip: str | None = None,
) -> dict:
    """检验人员在复核确认前修改备注。

    草稿、已退回、待复核都允许；已确认一律拒绝，后续只能走受控更正。
    """
    record = vmodel.find(db, record_id)
    if record is None:
        raise NotFoundError("记录不存在")
    if (actor or {}).get("id") != record.get("operator_id"):
        raise ForbiddenError("只能修改自己的校验记录")
    if record["status"] == "confirmed":
        raise ConflictError("记录已复核确认，不能修改备注")
    if record["status"] not in ("draft", "rejected", "pending_review"):
        raise ConflictError(
            f"当前状态（{STATUS_LABELS.get(record['status'], record['status'])}）不能修改备注")

    text = (remark or "").strip()[:255] or "无"
    if text == (record.get("remark") or "无"):
        return get_record(db, record_id, actor=actor)

    version_no = int(record["version_no"]) + 1
    at = now_iso()
    with db.transaction():
        vmodel.update_remark(db, record_id, remark=text, version_no=version_no)
        vmodel.insert_version(
            db, version_id=new_id(), verification_id=record_id,
            version_no=version_no, change_type="edit", changed_at=at,
            changed_by=(actor or {}).get("id"),
            reason="复核确认前修改备注",
            before_value=f"remark={record.get('remark') or '无'}",
            after_value=f"remark={text}",
        )
        audit.record(
            db, action="correct", actor=actor, target_type="verification",
            target_id=record_id,
            before={"remark": record.get("remark")}, after={"remark": text},
            detail=f"修改记录备注：{record['record_no']}", client_ip=client_ip)
    return get_record(db, record_id, actor=actor)


def verify_operator_manually(db, *, actor, record_id, operator_id, reason,
                             expected_version, client_ip=None):
    with db.transaction():
        record = vmodel.find(db, record_id)
        if not record:
            raise NotFoundError("记录不存在")
        _require_owner(actor or {}, record)
        if (actor or {}).get("role") != "operator":
            raise ForbiddenError("仅记录所属校验人员可补做人员核验")
        if (record["status"] not in ("draft", "rejected") or
                record.get("operator_identity_status") != "unverified" or vmodel.operator_identity_review(db, record_id)):
            raise ConflictError("当前记录无需人工人员核验，请刷新")
        if type(expected_version) is not int or expected_version != record["version_no"]:
            raise ConflictError("记录已更新，请刷新后重新核验")
        reason = str(reason or "").strip()
        if not reason or reason == "无":
            raise ValidationError("请填写人员核验依据")
        person = accounts_model.find_by_id(db, operator_id) if isinstance(operator_id, str) else None
        if not person or person["status"] != "active" or person["role"] != "operator" or not person["employee_no"]:
            raise ValidationError("请选择已启用且已配置编号的校验人员")
        if person["id"] != actor["id"]:
            raise ConflictError("所选人员与登录人员不一致，请由实际校验人员登录并重新导入录像")
        at = now_iso()
        review = {"operatorId": person["id"], "operatorName": person["display_name"],
                  "employeeNo": person["employee_no"], "reviewedBy": actor["id"],
                  "reviewedAt": at, "reason": reason}
        if not evidence.claim_version(db, record_id, expected_version, record["status"]):
            raise ConflictError("记录已更新，请刷新后重新核验")
        vmodel.insert_version(db, version_id=new_id(), verification_id=record_id,
                              version_no=expected_version + 1, change_type="edit", changed_at=at,
                              changed_by=actor["id"], reason=reason, before_value=vmodel.OPERATOR_IDENTITY_UNVERIFIED,
                              after_value=json.dumps(review, ensure_ascii=False))
        audit.record(db, action="correct", actor=actor, target_type="verification",
                     target_id=record_id, after=review, detail=f"人工核验人员：{reason}",
                     client_ip=client_ip)
    return get_record(db, record_id, actor=actor)


def submit_record(
    db: SQLiteDatabase,
    *,
    actor: dict | None,
    record_id: str,
    expected_version: int | None = None,
    client_ip: str | None = None,
) -> dict:
    record = vmodel.find(db, record_id)
    if record is None:
        raise NotFoundError("记录不存在")
    _require_owner(actor or {}, record)
    if expected_version is not None and expected_version != record["version_no"]:
        raise ConflictError("记录已更新，请刷新后重新提交")
    if record["status"] not in ("draft", "rejected"):
        raise ConflictError(
            f"当前状态（{STATUS_LABELS.get(record['status'], record['status'])}）"
            "不能提交复核")
    if (record.get("operator_identity_status") == "unverified" and
            not vmodel.operator_identity_review(db, record_id)):
        raise ConflictError("视频人员未核验，请先在记录详情中完成人工人员核验")

    measurements = vmodel.measurements_of(db, record_id)
    if len(measurements) != GROUPS_REQUIRED * REPEATS_REQUIRED:
        raise ConflictError(
            f"记录必须包含 {GROUPS_REQUIRED * REPEATS_REQUIRED} 次测量，"
            f"实际 {len(measurements)} 次")
    if any(m["judgement"] not in ("pass", "fail") for m in measurements):
        raise ConflictError("还有未判定的测量，不能提交复核")
    if record["overall_result"] not in ("pass", "fail"):
        raise ConflictError("总体结论未确定，不能提交复核")
    if vmodel.snapshot_of(db, record_id) is None:
        raise ConflictError("缺少配置快照，不能提交复核")

    version_no = int(record["version_no"]) + 1
    change_type = "resubmit" if record["status"] == "rejected" else "submit"
    at = now_iso()

    with db.transaction():
        if vmodel.find(db, record_id)["version_no"] != record["version_no"]:
            raise ConflictError("记录已更新，请刷新后重新提交")
        measurement_review.validate_record(db, vmodel.find(db, record_id))
        vmodel.set_release_status(db, record_id, compute_release_status(
            vmodel.extra_of(db, record_id), record["overall_result"]))
        vmodel.mark_submitted(db, record_id, at=at, by=(actor or {}).get("id"),
                              version_no=version_no)
        vmodel.insert_version(
            db,
            version_id=new_id(),
            verification_id=record_id,
            version_no=version_no,
            change_type=change_type,
            changed_at=at,
            changed_by=(actor or {}).get("id"),
            before_value=f"status={record['status']}",
            after_value="status=pending_review",
        )
        audit.record(
            db, action="submit", actor=actor, target_type="verification",
            target_id=record_id,
            detail=f"提交复核：{record['record_no']}",
            client_ip=client_ip,
        )

    return get_record(db, record_id, actor=actor)


def confirm_record(
    db: SQLiteDatabase,
    *,
    actor: dict | None,
    record_id: str,
    note: str | None = None,
    collection_time_checked: bool = False,
    expected_version: int | None = None,
    client_ip: str | None = None,
) -> dict:
    if not has_permission((actor or {}).get("role", ""), "verification.confirm"):
        raise ForbiddenError("没有复核确认权限")
    record = vmodel.find(db, record_id)
    if record is None:
        raise NotFoundError("记录不存在")
    if expected_version is not None and expected_version != record["version_no"]:
        raise ConflictError("记录已更新，请刷新后重新复核")
    if record["status"] != "pending_review":
        raise ConflictError(
            f"当前状态（{STATUS_LABELS.get(record['status'], record['status'])}）"
            "不能复核确认")
    if record["overall_result"] not in ("pass", "fail"):
        raise ConflictError("总体结论未确定，不能确认")
    collection_pending = (json.loads(record.get("frozen_context") or "{}").get("collection") or {}).get("timePending")
    if collection_pending and collection_time_checked is not True:
        raise ValidationError("此录像由手机离线采集或暂存，请先核对视频开始时间")

    measurements = vmodel.measurements_of(db, record_id)
    if len(measurements) != GROUPS_REQUIRED * REPEATS_REQUIRED:
        raise ConflictError(
            f"记录必须包含 {GROUPS_REQUIRED * REPEATS_REQUIRED} 次测量，"
            f"实际 {len(measurements)} 次")


    version_no = int(record["version_no"]) + 1
    at = now_iso()

    with db.transaction():
        if vmodel.find(db, record_id)["version_no"] != record["version_no"]:
            raise ConflictError("记录已更新，请刷新后重新确认")
        measurement_review.validate_record(db, vmodel.find(db, record_id))
        vmodel.set_release_status(db, record_id, compute_release_status(
            vmodel.extra_of(db, record_id), record["overall_result"]))
        vmodel.mark_confirmed(db, record_id, at=at, by=(actor or {}).get("id"),
                              version_no=version_no)
        vmodel.insert_version(
            db,
            version_id=new_id(),
            verification_id=record_id,
            version_no=version_no,
            change_type="confirm",
            changed_at=at,
            changed_by=(actor or {}).get("id"),
            reason=note,
            before_value="status=pending_review",
            after_value="status=confirmed",
        )
        audit.record(
            db, action="review", actor=actor, target_type="verification",
            target_id=record_id,
            detail=f"复核确认并锁定：{record['record_no']}"
                   + ("；已核对手机采集时间" if collection_pending else "")
                   + (f"（意见：{note}）" if note else ""),
            client_ip=client_ip,
        )
        evidence.save_revision(db, record_id, version_no, get_record(db, record_id, actor=actor))

    return get_record(db, record_id, actor=actor)


def reject_record(
    db: SQLiteDatabase,
    *,
    actor: dict | None,
    record_id: str,
    reason: str,
    expected_version: int | None = None,
    client_ip: str | None = None,
) -> dict:
    record = vmodel.find(db, record_id)
    if record is None:
        raise NotFoundError("记录不存在")
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError("退回必须填写原因")
    if expected_version is not None and expected_version != record["version_no"]:
        raise ConflictError("记录已更新，请刷新后重新复核")
    if record["status"] != "pending_review":
        raise ConflictError(
            f"当前状态（{STATUS_LABELS.get(record['status'], record['status'])}）"
            "不能退回")

    version_no = int(record["version_no"]) + 1
    at = now_iso()

    with db.transaction():
        if vmodel.find(db, record_id)["version_no"] != record["version_no"]:
            raise ConflictError("记录已更新，请刷新后重新退回")
        vmodel.mark_rejected(db, record_id, at=at, by=(actor or {}).get("id"),
                             version_no=version_no, reason=reason)
        vmodel.insert_version(
            db,
            version_id=new_id(),
            verification_id=record_id,
            version_no=version_no,
            change_type="reject",
            changed_at=at,
            changed_by=(actor or {}).get("id"),
            reason=reason,
            before_value="status=pending_review",
            after_value="status=rejected",
        )
        audit.record(
            db, action="review", actor=actor, target_type="verification",
            target_id=record_id, detail=f"退回：{record['record_no']}（原因：{reason}）",
            client_ip=client_ip,
        )

    return get_record(db, record_id, actor=actor)


# --------------------------------------------------------------------------- #
# 查询
# --------------------------------------------------------------------------- #
def _decorate(row: dict) -> dict:
    """把列表行转成界面用的驼峰形状。"""
    display_status = row["display_status"]
    return {
        "id": row["id"],
        "recordNo": row["record_no"],
        "status": row["status"],
        "statusLabel": STATUS_LABELS.get(row.get("status"), row.get("status")),
        "displayStatus": display_status,
        "displayStatusLabel": DISPLAY_STATUS_LABELS.get(display_status, display_status),
        "versionNo": row.get("version_no"),
        "verifiedOn": row.get("verified_on"),
        "result": row.get("overall_result"),
        "releaseStatus": compute_release_status(row, row.get("overall_result")),
        "resultLabel": RESULT_LABELS.get(row.get("overall_result"),
                                         row.get("overall_result") or "待判定"),
        "balanceSerial": row.get("balance_serial"),
        "balanceModel": row.get("balance_model"),
        "balanceId": row.get("balance_id"),
        "operatorId": row.get("operator_id"),
        "operatorName": row.get("operator_name"),
        "operatorLogin": row.get("operator_login"),
        "reviewerId": row.get("reviewer_id"),
        "reviewerName": row.get("reviewer_name"),
        "submittedAt": row.get("submitted_at"),
        "reviewedAt": row.get("reviewed_at"),
        "createdAt": row.get("created_at"),
        "updatedAt": row.get("updated_at") or row.get("created_at"),
        "rejectReason": row.get("reject_reason"),
        "lockedAt": row.get("locked_at"),
        "locked": bool(row.get("locked_at")),
        "remark": row.get("remark"),
        "measurementCount": row.get("measurement_count", 0),
        "failCount": row.get("fail_count", 0),
    }


def list_records(
    db: SQLiteDatabase,
    *,
    actor: dict | None,
    statuses: list[str] | None = None,
    balance_ids: list[str] | None = None,
    since: str | None = None,
    until: str | None = None,
    results: list[str] | None = None,
    own_only: bool = False,
    display_status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict:
    actor = actor or {}
    role = actor.get("role", "")
    # 没有 view_all 权限就只看自己的记录（FR-QRY-01 权限隔离）
    view_all = has_permission(role, "verification.view_all")
    operator_id = actor.get("id") if own_only or not view_all else None
    if not operator_id and (own_only or not view_all):
        raise ForbiddenError("没有查看记录的权限")

    statuses = [s for s in (statuses or []) if s in STATUS_LABELS]
    results = [r for r in (results or []) if r in RESULT_LABELS]
    if display_status and display_status not in DISPLAY_STATUS_LABELS:
        raise ValidationError("记录显示状态取值不合法")

    rows = vmodel.query(
        db, statuses=statuses or ["pending_review", "confirmed", "rejected"],
        balance_ids=balance_ids, since=since, until=until, results=results,
        operator_id=operator_id, display_status=display_status, limit=limit, offset=offset)
    total = vmodel.count(
        db, statuses=statuses or ["pending_review", "confirmed", "rejected"],
        balance_ids=balance_ids, since=since, until=until, results=results,
        operator_id=operator_id, display_status=display_status)

    return {
        "rows": [_decorate(row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
        "balances": [{"id": b["id"], "serialNo": b["serial_no"], "model": b.get("model")}
                     for b in balance_model.list_all(db)],
        "statuses": [{"value": key, "label": label}
                     for key, label in STATUS_LABELS.items() if key != "draft"],
        "results": [{"value": key, "label": label}
                    for key, label in RESULT_LABELS.items()],
    }


def _can_view(actor: dict, record: dict) -> bool:
    if has_permission(actor.get("role", ""), "verification.view_all"):
        return True
    return record.get("operator_id") == (actor or {}).get("id")


def _measurement_dict(row: dict) -> dict:
    """把明细行转成界面用的驼峰形状（原始示值仍是字符串）。"""
    return {
        "seq": row["seq"],
        "groupIndex": row["group_index"],
        "repeatIndex": row["repeat_index"],
        "nominalG": row["nominal_g"],
        "rawDisplayValue": row["raw_display_value"],
        "rawDisplayUnit": row["raw_display_unit"],
        "decimalPlaces": row["decimal_places"],
        "normalizedG": row["normalized_g"],
        "normalizedGText": format_measured_g(row["normalized_g"]),
        "lowerLimitG": row["lower_limit_g"],
        "upperLimitG": row["upper_limit_g"],
        "judgement": row["judgement"],
        "judgementLabel": RESULT_LABELS.get(row["judgement"], row["judgement"]),
        "measuredAt": row["measured_at"],
        "videoOffsetSec": row["video_offset_sec"],
        "confidence": row["confidence"],
        "needsReview": measurement_review.needs_review(row),
        "anomalies": measurement_review.anomalies(row),
        "reviewedBy": row.get("reviewed_by"),
        "reviewedAt": row.get("reviewed_at"),
        "reviewNote": row.get("review_note"),
        "original": json.loads(row["original_json"]) if row.get("original_json") else None,
        "isCorrected": bool(row["is_corrected"]),
    }


def _group_measurements(measurements):
    groups = []
    for item in measurements:
        if not groups or groups[-1]["groupIndex"] != item["groupIndex"]:
            groups.append({
                "groupIndex": item["groupIndex"],
                "nominalG": item["nominalG"],
                "lowerLimitG": item["lowerLimitG"],
                "upperLimitG": item["upperLimitG"],
                "items": [],
            })
        groups[-1]["items"].append(item)
    return groups


_CORRECTION_CONDITIONS = {
    "cleanliness": "cleanliness",
    "levelStatus": "level_status",
    "innerCalibResult": "inner_calib_result",
    "outerCalibResult": "outer_calib_result",
    "abnormalNote": "abnormal_note",
}
_CORRECTION_ROW_FIELDS = {
    "nominalG": "nominal_g", "groupIndex": "group_index", "repeatIndex": "repeat_index",
    "rawDisplayValue": "raw_display_value", "rawDisplayUnit": "raw_display_unit",
    "measuredAt": "measured_at", "videoOffsetSec": "video_offset_sec", "isCorrected": "is_corrected",
}


def _same_measurement_time(before, after):
    if before == after:
        return True
    if not before or not after:
        return False
    try:
        return datetime.fromisoformat(before.replace("Z", "+00:00")) == datetime.fromisoformat(after.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return False


def correction_detail(db, *, actor, correction_id):
    """Show the application against its own base version, using the approval rules for proposed readings."""
    if not has_permission((actor or {}).get("role", ""), "correction.approve"):
        raise ForbiddenError("没有更正审批权限")
    row = correction_model.find(db, correction_id)
    if not row:
        raise NotFoundError("更正申请不存在")
    correction = _correction_payload(row)
    changes = correction["changes"]
    rid = row["verification_id"]
    current = get_record(db, rid, actor=actor)
    current_version = current["record"]["versionNo"]
    base_version = changes.get("_baseVersion")
    if base_version is None and row["status"] == "pending":
        base_version = current_version

    versions = {saved["version_no"]: saved["payload"] for saved in evidence.revisions(db, rid)}

    def saved_version(number):
        if number is not None and number in versions:
            return json.loads(versions[number])
        if number == current_version:
            return current
        return None

    base = saved_version(base_version)
    record = (base or current)["record"]
    old_items = {item["seq"]: item for item in (base or {}).get("measurements", [])}
    updated = dict(old_items)
    conditions = dict(record.get("extra") or {})
    fields = []
    message = None
    can_approve = row["status"] == "pending" and base_version == current_version and record["status"] == "confirmed"
    if not base:
        message = "该申请的原版本未留存，无法核对完整测量明细。"
    elif row["status"] == "pending" and not can_approve:
        message = "正式记录版本已变化，请核对原申请并拒绝后重新发起。"

    for key in ("remark", *_CORRECTION_CONDITIONS):
        if key not in changes:
            continue
        before = record.get("remark") if key == "remark" else conditions.get(key)
        if base is None or before != changes[key]:
            fields.append({"key": key, "before": before if base else None, "after": changes[key]})
        if key != "remark":
            conditions[key] = changes[key]

    if base and row["status"] == "approved":
        formal = saved_version(base_version + 1)
        if formal:
            updated = {item["seq"]: item for item in formal["measurements"]}
        else:
            message = "更正后的正式版本未留存，当前仅显示申请前的测量明细。"
    elif base and changes.get("measurements"):
        previous = {
            seq: {old_key: item.get(key) for key, old_key in _CORRECTION_ROW_FIELDS.items()}
            for seq, item in old_items.items()
        }
        try:
            prepared = measurement_review.clean_edits(
                db, {"id": rid, "video_started_at": record.get("videoStartedAt")},
                changes["measurements"], {"id": row["requested_by"]}, row["reason"], previous_rows=previous)
            for seq, _, values in prepared:
                item = _measurement_dict({**values, "seq": seq, "confidence": old_items.get(seq, {}).get("confidence")})
                updated[seq] = item
        except (ValidationError, ConflictError) as exc:
            message = f"无法预览申请值。{exc}"
            can_approve = False

    measurements = []
    for seq, item in sorted(updated.items()):
        old = old_items.get(seq)
        changed = (old is None or any(
            old.get(key) != item.get(key) for key in ("rawDisplayValue", "rawDisplayUnit", "videoOffsetSec")
        ) or not _same_measurement_time(old.get("measuredAt"), item.get("measuredAt")))
        if changed:
            item = {**item, "correctionChanged": True, "correctionBefore": old}
        else:
            item = old
        measurements.append(item)
    result = _overall([item["judgement"] for item in measurements]) if len(measurements) == 9 else None
    release = ("unusable" if result == "fail" else compute_release_status({
        old_key: conditions.get(key) for key, old_key in _CORRECTION_CONDITIONS.items()
    })) if base else None
    return {
        "correction": correction, "record": record, "baseVersion": base_version,
        "groups": _group_measurements(measurements), "measurements": measurements,
        "fields": fields, "conditions": conditions if base else {}, "overallResult": result,
        "releaseStatus": release, "canApprove": can_approve, "previewMessage": message,
    }


def _visual_candidate_value(candidate):
    unit = candidate.get("display_unit")
    display = str(candidate.get("display_value", ""))
    if unit not in ("g", "mg") or len(display) > 32 or not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", display):
        return None
    value = Decimal(display)
    return value / 1000 if unit == "mg" else value


def _visual_prefill(record, candidates, weights, measurements):
    """按冻结砝码预填草稿视图，待人工保存时再生成测量明细。"""
    if record["status"] not in ("draft", "rejected") or len(weights) != 3:
        return []
    weights = sorted(weights, key=lambda weight: weight["nominal_g"], reverse=True)
    occupied = {item["seq"] for item in measurements}
    used_times = {Decimal(str(item["videoOffsetSec"])) for item in measurements
                  if item.get("videoOffsetSec") is not None}
    used_candidates = {((item.get("original") or {}).get("candidate") or {}).get("candidate_id")
                       for item in measurements}
    valid = []
    for candidate in candidates:
        value = _visual_candidate_value(candidate)
        if value is None or not candidate.get("candidate_id"):
            continue
        try:
            offset = Decimal(str(candidate.get("display_reading_timestamp")))
            if not offset.is_finite() or not 0 <= offset <= 86400:
                continue
        except (InvalidOperation, ValueError, TypeError):
            continue
        valid.append((offset, value, candidate))
    rows = []
    for offset, value, candidate in sorted(valid, key=lambda entry: entry[0]):
        if offset in used_times or candidate["candidate_id"] in used_candidates:
            continue
        distances = [(abs(value - Decimal(str(weight["nominal_g"]))) / Decimal(str(weight["nominal_g"])), index)
                     for index, weight in enumerate(weights)]
        distance, group = min(distances)
        # 5% 仅用于候选归组，合格判定仍使用记录冻结的容差。
        if distance > VISUAL_PREFILL_MAX_RELATIVE_DIFFERENCE or sum(d == distance for d, _ in distances) != 1:
            continue
        slots = [group * 3 + repeat for repeat in (1, 2, 3) if group * 3 + repeat not in occupied]
        if not slots:
            continue
        seq = slots[0]
        weight = weights[group]
        measured_at = None
        if record.get("video_started_at"):
            measured_at = (datetime.fromisoformat(record["video_started_at"]) +
                           timedelta(seconds=float(offset))).isoformat(timespec="seconds")
        row = _measurement_dict({
            "seq": seq, "group_index": group + 1, "repeat_index": (seq - 1) % 3 + 1,
            "nominal_g": weight["nominal_g"], "raw_display_value": str(candidate["display_value"]),
            "raw_display_unit": candidate["display_unit"],
            "decimal_places": len(str(candidate["display_value"]).split(".")[1]) if "." in str(candidate["display_value"]) else 0,
            "normalized_g": float(value), "lower_limit_g": weight["lower_limit_g"],
            "upper_limit_g": weight["upper_limit_g"],
            "judgement": judge(value, weight["lower_limit_g"], weight["upper_limit_g"]),
            "measured_at": measured_at, "video_offset_sec": float(offset),
            "confidence": candidate.get("confidence"), "needs_review": 1, "is_corrected": 0,
            "original_json": json.dumps({"source": "visual_prefill", "candidate": candidate}),
        })
        row.update(isPrefilled=True, candidateId=candidate["candidate_id"])
        rows.append(row)
        occupied.add(seq)
        used_times.add(offset)
        used_candidates.add(candidate["candidate_id"])
    return rows


def get_record(db: SQLiteDatabase, record_id: str, *, actor: dict | None) -> dict:
    record = vmodel.find(db, record_id)
    if record is None:
        raise NotFoundError("记录不存在")
    if not _can_view(actor or {}, record):
        raise ForbiddenError("没有查看该记录的权限")

    frozen = json.loads(record.get("frozen_context") or "{}")
    if frozen:
        record["balance_serial"] = frozen["balance"]["serial_no"]
        record["balance_model"] = frozen["balance"].get("model")
        record["balance_range_type"] = frozen["balance"].get("range_type")
        record["weight_set_no"] = frozen["weightSet"]["set_no"]
        record["operator_name"] = frozen.get("operator", {}).get("name")

    measurements = [_measurement_dict(row)
                    for row in vmodel.measurements_of(db, record_id)]
    snapshot = vmodel.snapshot_of(db, record_id)
    if snapshot and not frozen:
        record["balance_serial"] = snapshot.get("balance_serial_no")
        record["balance_model"] = snapshot.get("balance_model")
        record["balance_range_type"] = None
        record["weight_set_no"] = snapshot.get("weight_set_no")
    snapshot_weights = (vmodel.snapshot_weights_of(db, snapshot["id"])
                        if snapshot else [])
    if len(measurements) < 9 and len(snapshot_weights) == 3:
        # 旧部分草稿曾压缩缺测槽位；只读投影为固定九次位置，编辑时再事务化重排。
        order = {_nominal_key(w["nominal_g"]): i for i, w in enumerate(
            sorted(snapshot_weights, key=lambda w: w["nominal_g"], reverse=True), 1)}
        for item in measurements:
            group = order.get(_nominal_key(item["nominalG"]))
            if group:
                item["groupIndex"] = group
                item["seq"] = (group - 1) * 3 + item["repeatIndex"]
        measurements.sort(key=lambda item: item["seq"])
    candidates = json.loads(record.get("visual_candidates") or "[]")
    recognition = frozen.get("recognition") or {}
    if recognition.get("recognition_mode") == "visual_candidates" or (not recognition.get("recognition_mode") and not measurements):
        measurements.extend(_visual_prefill(record, candidates, snapshot_weights, measurements))
        measurements.sort(key=lambda item: item["seq"])
    measurement_review.add_video_observations(measurements, frozen.get("measurementObservations") or {}, candidates)
    versions = vmodel.versions_of(db, record_id)
    identity_review = None
    if record.get("operator_identity_status") == "unverified":
        identity_review = json.loads(vmodel.operator_identity_review(db, record_id) or "null")
    for version in versions:
        version["changeLabel"] = CHANGE_LABELS.get(version["change_type"],
                                                   version["change_type"])
        if version["change_type"] == "edit" and (version.get("after_value") or "").startswith("{"):
            detail = json.loads(version["after_value"])
            if detail.get("retake_seqs"):
                version["changeLabel"] = "重测留痕"
                version["retakeSeqs"] = detail["retake_seqs"]
    video = vmodel.video_of(db, record_id)
    task = task_model.by_record(db, record_id)
    extra = vmodel.extra_of(db, record_id)

    groups = _group_measurements(measurements)

    header = {
        "id": record["id"],
        "frozenContext": frozen,
        "visualCandidates": candidates,
        "tailMeasurementCandidate": measurement_review.tail_measurement_candidate(frozen),
        "recognitionEvidence": frozen.get("recognition") or {},
        "collection": frozen.get("collection") or {},
        "pdfs": evidence.pdfs(db, record_id),
        "revisions": [{"versionNo": r["version_no"], "createdAt": r["created_at"]}
                      for r in evidence.revisions(db, record_id)],
        "recordNo": record["record_no"],
        "status": record["status"],
        "statusLabel": STATUS_LABELS.get(record["status"], record["status"]),
        "versionNo": record["version_no"],
        "verifiedOn": record["verified_on"],
        "department": record["department"],
        "remark": record["remark"],
        "overallResult": record["overall_result"],
        "resultLabel": RESULT_LABELS.get(record["overall_result"],
                                         record["overall_result"] or "待判定"),
        "releaseStatus": compute_release_status(extra, record["overall_result"]),
        "operatorIdentityStatus": record.get("operator_identity_status"),
        "operatorIdentityReview": identity_review,
        "operatorIdentityOptions": [
            {"id": user["id"], "name": user["display_name"], "employeeNo": user["employee_no"]}
            for user in accounts_model.list_users(db)
            if user["role"] == "operator" and user["status"] == "active" and user["employee_no"]
        ] if (record.get("operator_identity_status") == "unverified"
              and not identity_review and record["status"] in ("draft", "rejected")
              and (actor or {}).get("role") == "operator" and actor["id"] == record["operator_id"]) else [],
        "videoOperatorNo": record.get("video_operator_no"),
        "template": template_service.template_for_record(db, record),
        "extra": {
            "cleanliness": (extra or {}).get("cleanliness"),
            "levelStatus": (extra or {}).get("level_status"),
            "innerCalibResult": (extra or {}).get("inner_calib_result"),
            "outerCalibResult": (extra or {}).get("outer_calib_result"),
            "abnormalNote": (extra or {}).get("abnormal_note"),
            "updatedAt": (extra or {}).get("updated_at"),
        },
        "timeStatus": record["time_status"],
        "timeStatusLabel": TIME_STATUS_LABELS.get(record["time_status"],
                                                  record["time_status"] or "—"),
        "videoStartedAt": record["video_started_at"],
        "submittedAt": record["submitted_at"],
        "reviewedAt": record["reviewed_at"],
        "lockedAt": record["locked_at"],
        "updatedAt": record.get("updated_at") or record["created_at"],
        "rejectReason": record["reject_reason"],
        "locked": bool(record["locked_at"]),
        "balance": {
            "id": record["balance_id"],
            "serialNo": record["balance_serial"],
            "model": record["balance_model"],
            "rangeType": record["balance_range_type"],
        },
        "weightSet": {"id": record["weight_set_id"], "setNo": record["weight_set_no"],
                      "calibrationDueOn": (frozen.get("weightSet") or {}).get("calibration_due_on")},
        "operator": {"id": record["operator_id"], "name": record["operator_name"],
                     "loginName": record["operator_login"]},
        "reviewer": {"id": record["reviewer_id"], "name": record["reviewer_name"],
                     "loginName": record["reviewer_login"]},
        "video": media_service.metadata(record_id, video),
        "taskId": task["id"] if task else None,
        "versions": versions,
        "snapshot": (dict(snapshot, weights=snapshot_weights)
                     if snapshot else None),
    }

    return {"record": header, "measurements": measurements, "groups": groups}


# --------------------------------------------------------------------------- #
# 趋势
# --------------------------------------------------------------------------- #
def trend(
    db: SQLiteDatabase,
    *,
    actor: dict | None,
    balance_id: str,
    nominal_g,
    since: str | None = None,
    until: str | None = None,
) -> dict:
    if not balance_id:
        raise ValidationError("请选择天平")
    if nominal_g is None or str(nominal_g).strip() == "":
        raise ValidationError("请选择砝码标称值")
    balance = balance_model.find_by_id(db, balance_id)
    if balance is None:
        raise NotFoundError("天平不存在")

    nominal = _decimal(nominal_g, "砝码标称值")
    since = _check_date(since) if since else "0001-01-01"
    until = _check_date(until) if until else "9999-12-31"

    rows = vmodel.confirmed_trend_rows(
        db, balance_id=balance_id, nominal_g=float(nominal),
        since=since, until=until)

    points = []
    record_ids = set()
    outliers = 0
    for row in rows:
        lower = row.get("lower_limit_g")
        upper = row.get("upper_limit_g")
        value = row.get("normalized_g")
        outside = (value is not None and lower is not None and upper is not None
                   and not (lower <= value <= upper))
        outlier = bool(outside or row.get("judgement") == "fail")
        if outlier:
            outliers += 1
        record_ids.add(row["verification_id"])
        points.append({
            "recordId": row["verification_id"],
            "recordNo": row["record_no"],
            "date": row["verified_on"],
            "measuredAt": row.get("measured_at"),
            "repeat": row["repeat_index"],
            "value": value,
            "lower": lower,
            "upper": upper,
            "judgement": row.get("judgement"),
            "result": row.get("overall_result"),
            "resultLabel": RESULT_LABELS.get(row.get("overall_result"),
                                             row.get("overall_result") or "待判定"),
            "outlier": outlier,
        })

    nominals = vmodel.nominals_of_confirmed(db, balance_id)
    return {
        "balance": {"id": balance["id"], "serialNo": balance["serial_no"],
                    "model": balance.get("model")},
        "nominalG": float(nominal),
        "unit": "g",
        "since": since,
        "until": until,
        "points": points,
        "stats": {
            "records": len(record_ids),
            "measurements": len(points),
            "outliers": outliers,
            "unit": "g",
        },
        "nominals": nominals,
    }


def nominals_of(
    db: SQLiteDatabase,
    *,
    actor: dict | None,
    balance_id: str,
) -> dict:
    """某台天平在已确认记录里出现过的砝码标称值。"""
    if not balance_id:
        raise ValidationError("请选择天平")
    balance = balance_model.find_by_id(db, balance_id)
    if balance is None:
        raise NotFoundError("天平不存在")
    return {
        "balance": {"id": balance["id"], "serialNo": balance["serial_no"],
                    "model": balance.get("model")},
        "nominals": vmodel.nominals_of_confirmed(db, balance_id),
    }
