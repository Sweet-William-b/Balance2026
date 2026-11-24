"""天平清单与砝码套装接口（FR-CFG-01 / BR-06）。

    GET   /api/balances                     天平列表（含量程）
    POST  /api/balances                     新增天平
    PATCH /api/balances/{id}                修改天平 / 量程
    POST  /api/balances/{id}/status         启用 / 停用
    GET   /api/weight-sets                  砝码套装列表（含标称值）
    POST  /api/weight-sets                  新增套装
    PATCH /api/weight-sets/{id}             修改标称值 / 备注
    POST  /api/weight-sets/{id}/status      启用 / 停用

★ 维护权限在复核确认人员（balance.manage / weight_set.manage）。
★ 变更不影响历史记录：记录里冻结的是 config_snapshot。
"""

from __future__ import annotations

from services import balances as ledger
from services.errors import ValidationError

from .request import Request


def _active(request: Request) -> bool:
    active = request.get("active")
    if not isinstance(active, bool):
        raise ValidationError("字段 active 必须是 true 或 false")
    return active


def list_balances(request: Request) -> tuple[int, dict]:
    return 200, {"ok": True, "balances": ledger.list_balances(request.db),
                 "rangeTypes": [{"value": "single", "label": "单量程"},
                                {"value": "dual", "label": "双量程"}]}


def create_balance(request: Request) -> tuple[int, dict]:
    balance = ledger.create_balance(
        request.db,
        actor=request.actor,
        serial_no=request.need_str("serialNo", label="天平编号"),
        device_serial=request.get("deviceSerial"),
        internal_calibration_method=request.get("internalCalibrationMethod"),
        stability_marker=request.get("stabilityMarker"),
        default_weight_set_id=request.get("defaultWeightSetId"),
        template_id=request.get("templateId"),
        used_nominals=request.get("usedNominals"),
        model=request.get("model"),
        department=request.get("department"),
        range_type=request.get("rangeType") or "single",
        rule_version=request.get("ruleVersion"),
        note=request.get("note"),
        ranges=request.get("ranges"),
        client_ip=request.client_ip,
    )
    return 201, {"ok": True, "balance": balance}


def update_balance(request: Request) -> tuple[int, dict]:
    balance = ledger.update_balance(
        request.db,
        actor=request.actor,
        balance_id=request.path_param("id"),
        device_serial=request.get("deviceSerial"),
        internal_calibration_method=request.get("internalCalibrationMethod"),
        stability_marker=request.get("stabilityMarker"),
        default_weight_set_id=request.get("defaultWeightSetId"),
        template_id=request.get("templateId"),
        used_nominals=request.get("usedNominals"),
        model=request.get("model"),
        department=request.get("department"),
        range_type=request.get("rangeType"),
        rule_version=request.get("ruleVersion"),
        note=request.get("note"),
        ranges=request.get("ranges"),
        client_ip=request.client_ip,
    )
    return 200, {"ok": True, "balance": balance}


def set_balance_status(request: Request) -> tuple[int, dict]:
    balance = ledger.set_balance_active(
        request.db,
        actor=request.actor,
        balance_id=request.path_param("id"),
        active=_active(request),
        client_ip=request.client_ip,
    )
    return 200, {"ok": True, "balance": balance}


def list_weight_sets(request: Request) -> tuple[int, dict]:
    return 200, {"ok": True,
                 "weightSets": ledger.list_weight_sets(request.db)}


def create_weight_set(request: Request) -> tuple[int, dict]:
    weight_set = ledger.create_weight_set(
        request.db,
        actor=request.actor,
        set_no=request.need_str("setNo", label="砝码套装编号"),
        nominals=request.get("nominals"),
        note=request.get("note"),
        calibration_due_on=request.get("calibrationDueOn"),
        client_ip=request.client_ip,
    )
    return 201, {"ok": True, "weightSet": weight_set}


def update_weight_set(request: Request) -> tuple[int, dict]:
    weight_set = ledger.update_weight_set(
        request.db,
        actor=request.actor,
        set_id=request.path_param("id"),
        nominals=request.get("nominals"),
        note=request.get("note"),
        calibration_due_on=request.get("calibrationDueOn"),
        client_ip=request.client_ip,
    )
    return 200, {"ok": True, "weightSet": weight_set}


def set_weight_set_status(request: Request) -> tuple[int, dict]:
    weight_set = ledger.set_weight_set_active(
        request.db,
        actor=request.actor,
        set_id=request.path_param("id"),
        active=_active(request),
        client_ip=request.client_ip,
    )
    return 200, {"ok": True, "weightSet": weight_set}
