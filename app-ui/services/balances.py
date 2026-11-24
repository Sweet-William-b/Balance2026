"""天平与砝码台账的业务逻辑（FR-CFG-01 / BR-06）。

★ 维护者：复核确认人员（``balance.manage`` / ``weight_set.manage``）。
★ 停用不删除：历史记录靠 ``config_snapshot`` 冻结，配置变更不会改写历史。
★ 每一次变更都写审计（``config_change`` + 前后值）。
"""

from __future__ import annotations

from datetime import date
from typing import Any

from db import SQLiteDatabase, date_only
from models import balance as balance_model
from models import templates as template_model
from models import weights as weights_model

from . import audit
from . import templates as template_service
from .errors import ConflictError, NotFoundError, ValidationError

RANGE_TYPES = ("single", "dual")
CALIBRATION_METHODS = ("auto", "manual", "na")
DEFAULT_TOLERANCE_PCT = 0.05


# --------------------------------------------------------------------------- #
# 校验小工具
# --------------------------------------------------------------------------- #
def _required_text(value: Any, label: str, *, limit: int = 64) -> str:
    text = (str(value).strip() if value is not None else "")
    if not text:
        raise ValidationError(f"{label}不能为空")
    if len(text) > limit:
        raise ValidationError(f"{label}最多 {limit} 个字符")
    return text


def _optional_text(value: Any, *, limit: int = 255) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if len(text) > limit:
        raise ValidationError(f"文本最多 {limit} 个字符")
    return text or None


def _positive_number(value: Any, label: str, *, default: float | None = None) -> float:
    if value is None or value == "":
        if default is None:
            raise ValidationError(f"{label} 不能为空")
        return float(default)
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"{label} 必须是数字") from exc
    if number <= 0:
        raise ValidationError(f"{label} 必须大于 0")
    return number


def _check_range_type(value: Any) -> str:
    range_type = str(value or "").strip()
    if range_type not in RANGE_TYPES:
        raise ValidationError("量程类型只能是单量程（single）或双量程（dual）")
    return range_type


def _ranges_from(db: SQLiteDatabase, payload: Any, range_type: str) -> list[dict]:
    if not isinstance(payload, list) or not payload:
        raise ValidationError("至少要配置一个量程")
    ranges = []
    for index, item in enumerate(payload, start=1):
        if not isinstance(item, dict):
            raise ValidationError(f"第 {index} 个量程格式不正确")
        set_id = _optional_text(item.get("weightSetId"), limit=36)
        if set_id:
            if weights_model.find_by_id(db, set_id) is None:
                raise NotFoundError(f"量程 {index} 的砝码套装不存在")
        used_nominals = item.get("usedNominals")
        used_ids = _used_item_ids(db, set_id, used_nominals) if used_nominals else []
        ranges.append({
            "maxValueG": _positive_number(item.get("maxValueG"), f"量程 {index} 的 Max"),
            "divisionMg": _positive_number(item.get("divisionMg"), f"量程 {index} 的分度值 d"),
            "tolerancePct": _positive_number(
                item.get("tolerancePct"), f"量程 {index} 的容差",
                default=DEFAULT_TOLERANCE_PCT),
            "weightSetId": set_id,
            "usedIds": used_ids or [],
        })

    if range_type == "single" and len(ranges) != 1:
        raise ValidationError("单量程天平只能配置一个量程")
    if range_type == "dual" and len(ranges) != 2:
        raise ValidationError("双量程天平必须配置两个量程")

    ranges.sort(key=lambda item: item["maxValueG"])
    return ranges


def _nominals_from(payload: Any) -> list[float]:
    if not isinstance(payload, list) or not payload:
        raise ValidationError("至少要有一个砝码标称值")
    seen: set[float] = set()
    nominals: list[float] = []
    for value in payload:
        number = _positive_number(value, "砝码标称值")
        if number in seen:
            raise ValidationError(f"砝码标称值重复：{number:g} g")
        seen.add(number)
        nominals.append(number)
    nominals.sort(reverse=True)
    return nominals


# --------------------------------------------------------------------------- #
# 视图
# --------------------------------------------------------------------------- #
def _balance_view(db: SQLiteDatabase, row: dict) -> dict:
    used = balance_model.used_weights_of(db, row["id"])
    set_row = (weights_model.find_by_id(db, row["default_weight_set_id"])
               if row.get("default_weight_set_id") else None)
    template = (template_model.find_by_id(db, row["template_id"])
                if row.get("template_id") else None)
    ranges = []
    for item in balance_model.ranges_of(db, row["id"]):
        range_set = (weights_model.find_by_id(db, item["weight_set_id"])
                     if item.get("weight_set_id") else None)
        range_used = balance_model.range_used_weights_of(db, item["id"])
        ranges.append({
            "id": item["id"],
            "rangeIndex": item["range_index"],
            "maxValueG": item["max_value_g"],
            "divisionMg": item["division_mg"],
            "tolerancePct": item["tolerance_pct"],
            "weightSetId": item.get("weight_set_id"),
            "weightSetNo": range_set.get("set_no") if range_set else None,
            "usedWeights": [
                {"id": w["weight_item_id"], "nominalG": w["nominal_g"],
                 "itemNo": w.get("item_no"), "position": w["position"]}
                for w in range_used
            ],
        })
    return {
        "id": row["id"],
        "serialNo": row["serial_no"],
        "deviceSerial": row.get("device_serial"),
        "model": row.get("model"),
        "department": row.get("department"),
        "rangeType": row.get("range_type"),
        "internalCalibrationMethod": row.get("internal_calibration_method"),
        "stabilityMarker": row.get("stability_marker") or "unspecified",
        "defaultWeightSetId": row.get("default_weight_set_id"),
        "defaultWeightSetNo": set_row.get("set_no") if set_row else None,
        "templateId": row.get("template_id"),
        "templateName": template.get("name") if template else None,
        "usedWeights": [
            {
                "id": item["weight_item_id"],
                "nominalG": item["nominal_g"],
                "itemNo": item.get("item_no"),
                "position": item["position"],
            }
            for item in used
        ],
        "usedNominals": [item["nominal_g"] for item in used],
        "status": row["status"],
        "ruleVersion": row.get("rule_version"),
        "note": row.get("note"),
        "ranges": ranges,
    }


def _weight_set_view(db: SQLiteDatabase, row: dict) -> dict:
    return {
        "id": row["id"],
        "setNo": row["set_no"],
        "calibrationDueOn": row.get("calibration_due_on"),
        "calibrationExpired": bool(row.get("calibration_due_on") and row["calibration_due_on"] < date_only()),
        "status": row["status"],
        "note": row.get("note"),
        "items": [
            {"nominalG": item["nominal_g"], "itemNo": item.get("item_no")}
            for item in weights_model.items_of(db, row["id"])
        ],
    }


def list_balances(db: SQLiteDatabase, *, include_disabled: bool = True) -> list[dict]:
    return [_balance_view(db, row)
            for row in balance_model.list_all(db, include_disabled=include_disabled)]


def list_weight_sets(db: SQLiteDatabase, *,
                     include_disabled: bool = True) -> list[dict]:
    return [_weight_set_view(db, row)
            for row in weights_model.list_all(db, include_disabled=include_disabled)]


def get_balance(db: SQLiteDatabase, balance_id: str) -> dict:
    row = balance_model.find_by_id(db, balance_id)
    if row is None:
        raise NotFoundError("天平不存在")
    return _balance_view(db, row)


def get_weight_set(db: SQLiteDatabase, set_id: str) -> dict:
    row = weights_model.find_by_id(db, set_id)
    if row is None:
        raise NotFoundError("砝码套装不存在")
    return _weight_set_view(db, row)


def record_options(db: SQLiteDatabase) -> dict:
    """生成记录时的下拉选项：在用天平（含量程）与在用砝码套装。"""
    balances = [
        {
            "id": balance["id"],
            "serialNo": balance["serialNo"],
            "deviceSerial": balance.get("deviceSerial"),
            "model": balance.get("model"),
            "department": balance.get("department"),
            "rangeType": balance.get("rangeType"),
            "defaultWeightSetId": balance.get("defaultWeightSetId"),
            "defaultWeightSetNo": balance.get("defaultWeightSetNo"),
            "usedNominals": balance.get("usedNominals") or [],
            "ranges": [
                {
                    "rangeIndex": item["rangeIndex"],
                    "maxValueG": item["maxValueG"],
                    "divisionMg": item["divisionMg"],
                    "tolerancePct": item["tolerancePct"],
                }
                for item in balance["ranges"]
            ],
        }
        for balance in list_balances(db, include_disabled=False)
    ]
    weight_sets = [
        {
            "id": weight_set["id"],
            "setNo": weight_set["setNo"],
            "items": [
                {"nominalG": item["nominalG"], "itemNo": item["itemNo"]}
                for item in weight_set["items"]
            ],
        }
        for weight_set in list_weight_sets(db, include_disabled=False)
    ]
    return {"balances": balances, "weightSets": weight_sets, "today": date_only()}


# --------------------------------------------------------------------------- #
# 天平维护
# --------------------------------------------------------------------------- #
def _calibration_method(value: Any, *, default: str | None = None) -> str | None:
    if value is None or str(value).strip() == "":
        return default
    method = str(value).strip().lower()
    if method not in CALIBRATION_METHODS:
        raise ValidationError("内部校正方式只能是自动（auto）、手动（manual）或 NA")
    return method


def _device_serial(value: Any) -> str | None:
    if value is None or str(value).strip() == "":
        return None
    return _required_text(value, "天平唯一号", limit=64)


def _used_item_ids(db: SQLiteDatabase, set_id: str | None,
                   used_nominals: Any) -> list[str] | None:
    """把三个标称值映射到整盒套装里的 weight_item；空表示不设置。"""
    if used_nominals is None:
        return None
    if not isinstance(used_nominals, list):
        raise ValidationError("固定使用的砝码必须是数组")
    if not used_nominals:
        return []
    if not set_id:
        raise ValidationError("设置固定使用的砝码前，请先选择砝码套装")
    if len(used_nominals) != 3:
        raise ValidationError("固定使用的砝码必须正好三个")

    set_row = weights_model.find_by_id(db, set_id)
    if set_row is None:
        raise NotFoundError("砝码套装不存在")
    items = weights_model.items_of(db, set_id)
    by_nominal = {round(float(item["nominal_g"]), 6): item for item in items}
    result: list[str] = []
    seen: set[float] = set()
    for raw in used_nominals:
        nominal = round(_positive_number(raw, "固定使用的砝码标称值"), 6)
        if nominal in seen:
            raise ValidationError("固定使用的三个砝码不能重复")
        seen.add(nominal)
        item = by_nominal.get(nominal)
        if item is None:
            raise ValidationError(
                f"标称值 {nominal:g} g 不在套装 {set_row['set_no']} 里")
        result.append(item["id"])
    return result


def _stability_marker(value: str | None) -> str | None:
    if value is not None and value not in ("unspecified", "unit_visible", "degree_disappears"):
        raise ValidationError("设备稳定标志不受支持")
    return value


def create_balance(
    db: SQLiteDatabase,
    *,
    actor: dict | None,
    serial_no: str,
    model: str | None = None,
    department: str | None = None,
    range_type: str = "single",
    rule_version: str | None = None,
    note: str | None = None,
    device_serial: str | None = None,
    internal_calibration_method: str | None = None,
    stability_marker: str | None = None,
    default_weight_set_id: str | None = None,
    template_id: str | None = None,
    used_nominals: Any = None,
    ranges: Any = None,
    client_ip: str | None = None,
) -> dict:
    serial_no = _required_text(serial_no, "天平编号")
    range_type = _check_range_type(range_type)
    if balance_model.find_by_serial(db, serial_no) is not None:
        raise ConflictError(f"天平编号 {serial_no} 已存在")
    device_serial = _device_serial(device_serial)
    if device_serial and balance_model.find_by_device_serial(db, device_serial):
        raise ConflictError(f"天平唯一号 {device_serial} 已存在")
    parsed = _ranges_from(db, ranges, range_type)
    method = _calibration_method(internal_calibration_method, default="manual")
    set_id = _optional_text(default_weight_set_id, limit=36) if default_weight_set_id else None
    if set_id and weights_model.find_by_id(db, set_id) is None:
        raise NotFoundError("砝码套装不存在")
    used_ids = _used_item_ids(db, set_id, used_nominals)
    if template_id:
        template = template_model.find_by_id(db, template_id)
        if template is None or template["status"] != "active":
            raise NotFoundError("记录模板不存在或已停用")
    else:
        template_id = None

    with db.transaction():
        balance_id = balance_model.insert(
            db, serial_no=serial_no, model=_optional_text(model),
            department=_optional_text(department), range_type=range_type,
            status="active", rule_version=_optional_text(rule_version) or "V1.0",
            note=_optional_text(note),
            device_serial=device_serial,
            internal_calibration_method=method,
            stability_marker=_stability_marker(stability_marker),
            default_weight_set_id=set_id,
            template_id=template_id,
            created_by=(actor or {}).get("id"))
        for index, item in enumerate(parsed, start=1):
            range_id = balance_model.insert_range(
                db, balance_id=balance_id, range_index=index,
                max_value_g=item["maxValueG"], division_mg=item["divisionMg"],
                tolerance_pct=item["tolerancePct"],
                weight_set_id=item["weightSetId"])
            if item["usedIds"]:
                balance_model.replace_range_used_weights(
                    db, range_id, item["usedIds"])
        if used_ids:
            balance_model.replace_used_weights(db, balance_id, used_ids)
        audit.record(
            db, action="config_change", actor=actor, target_type="balance",
            target_id=balance_id,
            after={"serial_no": serial_no, "device_serial": device_serial,
                   "internal_calibration_method": method, "stability_marker": stability_marker,
                   "default_weight_set_id": set_id,
                   "used_nominals": used_nominals,
                   "range_type": range_type, "ranges": parsed},
            detail=f"新增天平 {serial_no}", client_ip=client_ip)

    return get_balance(db, balance_id)


def update_balance(
    db: SQLiteDatabase,
    *,
    actor: dict | None,
    balance_id: str,
    model: str | None = None,
    department: str | None = None,
    range_type: str | None = None,
    rule_version: str | None = None,
    note: str | None = None,
    device_serial: str | None = None,
    internal_calibration_method: str | None = None,
    stability_marker: str | None = None,
    default_weight_set_id: str | None = None,
    template_id: str | None = None,
    used_nominals: Any = None,
    ranges: Any = None,
    client_ip: str | None = None,
) -> dict:
    """修改天平资料 / 量程。

    ``None`` 表示"不修改"；``""`` 表示清空可空字段。
    量程一旦提供就**整组替换**（历史记录用的是快照，不受影响）。
    """
    row = balance_model.find_by_id(db, balance_id)
    if row is None:
        raise NotFoundError("天平不存在")

    before = _balance_view(db, row)
    target_type = _check_range_type(range_type) if range_type else row["range_type"]
    parsed = None
    if ranges is not None:
        parsed = _ranges_from(db, ranges, target_type)
    elif range_type and target_type != row["range_type"]:
        raise ValidationError("修改量程类型时必须同时提供新的量程参数")

    device = _device_serial(device_serial)
    if device and device != row.get("device_serial"):
        duplicate = balance_model.find_by_device_serial(db, device)
        if duplicate and duplicate["id"] != balance_id:
            raise ConflictError(f"天平唯一号 {device} 已存在")

    method = _calibration_method(internal_calibration_method)
    set_id = None
    if default_weight_set_id is not None:
        set_id = _optional_text(default_weight_set_id, limit=36) or ""
        if set_id and weights_model.find_by_id(db, set_id) is None:
            raise NotFoundError("砝码套装不存在")

    target_set_id = set_id if set_id is not None else row.get("default_weight_set_id")
    used_ids = _used_item_ids(db, target_set_id, used_nominals)
    if template_id is not None:
        template_id = _optional_text(template_id, limit=36) or ""
        if template_id:
            template = template_model.find_by_id(db, template_id)
            if template is None or template["status"] != "active":
                raise NotFoundError("记录模板不存在或已停用")

    with db.transaction():
        balance_model.update(
            db, balance_id,
            model=model, department=department,
            range_type=target_type if range_type else None,
            rule_version=rule_version, note=note,
            device_serial=device,
            internal_calibration_method=method,
            stability_marker=_stability_marker(stability_marker),
            default_weight_set_id=set_id,
            template_id=template_id,
            updated_by=(actor or {}).get("id"))
        if parsed is not None:
            balance_model.delete_ranges(db, balance_id)
            for index, item in enumerate(parsed, start=1):
                range_id = balance_model.insert_range(
                    db, balance_id=balance_id, range_index=index,
                    max_value_g=item["maxValueG"],
                    division_mg=item["divisionMg"],
                    tolerance_pct=item["tolerancePct"],
                    weight_set_id=item["weightSetId"])
                if item["usedIds"]:
                    balance_model.replace_range_used_weights(
                        db, range_id, item["usedIds"])
        if used_ids is not None:
            balance_model.replace_used_weights(db, balance_id, used_ids)
        after = _balance_view(db, balance_model.find_by_id(db, balance_id))
        audit.record(
            db, action="config_change", actor=actor, target_type="balance",
            target_id=balance_id, before=before, after=after,
            detail=f"修改天平 {row['serial_no']}", client_ip=client_ip)

    return get_balance(db, balance_id)


def set_balance_active(
    db: SQLiteDatabase,
    *,
    actor: dict | None,
    balance_id: str,
    active: bool,
    client_ip: str | None = None,
) -> dict:
    row = balance_model.find_by_id(db, balance_id)
    if row is None:
        raise NotFoundError("天平不存在")
    active = bool(active)
    wanted = "active" if active else "disabled"
    if row["status"] == wanted:
        return _balance_view(db, row)

    with db.transaction():
        balance_model.set_status(
            db, balance_id, active=active,
            changed_by=(actor or {}).get("id"))
        audit.record(
            db, action="config_change", actor=actor, target_type="balance",
            target_id=balance_id,
            before={"status": row["status"]}, after={"status": wanted},
            detail=("启用天平 " if active else "停用天平 ") + row["serial_no"],
            client_ip=client_ip)

    return get_balance(db, balance_id)


# --------------------------------------------------------------------------- #
# 砝码套装维护
# --------------------------------------------------------------------------- #
def _calibration_due_on(value: str | None) -> str | None:
    if value in (None, ""):
        return None
    if isinstance(value, str):
        try:
            parsed = date.fromisoformat(value)
            if parsed.isoformat() == value:
                return value
        except ValueError:
            pass
    raise ValidationError("砝码校准有效期须为 YYYY-MM-DD")


def create_weight_set(
    db: SQLiteDatabase,
    *,
    actor: dict | None,
    set_no: str,
    nominals: Any,
    note: str | None = None,
    calibration_due_on: str | None = None,
    client_ip: str | None = None,
) -> dict:
    set_no = _required_text(set_no, "砝码套装编号")
    if weights_model.find_by_set_no(db, set_no) is not None:
        raise ConflictError(f"砝码套装编号 {set_no} 已存在")
    parsed = _nominals_from(nominals)

    with db.transaction():
        set_id = weights_model.insert_set(
            db, set_no=set_no, note=_optional_text(note),
            calibration_due_on=_calibration_due_on(calibration_due_on),
            created_by=(actor or {}).get("id"))
        for nominal in parsed:
            weights_model.insert_item(db, set_id=set_id, nominal_g=nominal)
        audit.record(
            db, action="config_change", actor=actor, target_type="weight_set",
            target_id=set_id,
            after=_weight_set_view(db, weights_model.find_by_id(db, set_id)),
            detail=f"新增砝码套装 {set_no}", client_ip=client_ip)

    return get_weight_set(db, set_id)


def update_weight_set(
    db: SQLiteDatabase,
    *,
    actor: dict | None,
    set_id: str,
    nominals: Any = None,
    note: str | None = None,
    calibration_due_on: str | None = None,
    client_ip: str | None = None,
) -> dict:
    row = weights_model.find_by_id(db, set_id)
    if row is None:
        raise NotFoundError("砝码套装不存在")
    before = _weight_set_view(db, row)
    parsed = _nominals_from(nominals) if nominals is not None else None

    if parsed is not None:
        referenced = db.scalar(
            "SELECT COUNT(*) AS n FROM balance_used_weight buw "
            "JOIN weight_item wi ON wi.id = buw.weight_item_id "
            "WHERE wi.weight_set_id = ?", (set_id,))
        if int(referenced or 0) > 0:
            raise ConflictError(
                "该套装已被天平的固定使用砝码引用，不能直接改标称值；"
                "请先解除引用或新建套装")

    with db.transaction():
        weights_model.update_set(
            db, set_id, note=note,
            calibration_due_on=(_calibration_due_on(calibration_due_on) or ""
                                if calibration_due_on is not None else None),
            updated_by=(actor or {}).get("id"))
        if parsed is not None:
            weights_model.delete_items(db, set_id)
            for nominal in parsed:
                weights_model.insert_item(db, set_id=set_id, nominal_g=nominal)
        after = _weight_set_view(db, weights_model.find_by_id(db, set_id))
        audit.record(
            db, action="config_change", actor=actor, target_type="weight_set",
            target_id=set_id, before=before, after=after,
            detail=f"修改砝码套装 {row['set_no']}", client_ip=client_ip)

    return get_weight_set(db, set_id)


def set_weight_set_active(
    db: SQLiteDatabase,
    *,
    actor: dict | None,
    set_id: str,
    active: bool,
    client_ip: str | None = None,
) -> dict:
    row = weights_model.find_by_id(db, set_id)
    if row is None:
        raise NotFoundError("砝码套装不存在")
    active = bool(active)
    wanted = "active" if active else "disabled"
    if row["status"] == wanted:
        return _weight_set_view(db, row)

    with db.transaction():
        weights_model.set_status(
            db, set_id, active=active, changed_by=(actor or {}).get("id"))
        audit.record(
            db, action="config_change", actor=actor, target_type="weight_set",
            target_id=set_id,
            before={"status": row["status"]}, after={"status": wanted},
            detail=("启用砝码套装 " if active else "停用砝码套装 ") + row["set_no"],
            client_ip=client_ip)

    return get_weight_set(db, set_id)
