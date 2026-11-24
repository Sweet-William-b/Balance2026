"""v1 上传前配置：上传策略、可选天平、砝码套装。"""

from __future__ import annotations

from services import balances as balances_service

from . import policy
from ..request import Request


def upload_policy(request: Request) -> tuple[int, dict]:
    return 200, policy.upload_policy()


def balances(request: Request) -> tuple[int, dict]:
    items = [
        {
            "id": balance["id"],
            "name": balance["serialNo"],
            "model": balance.get("model"),
            "department": balance.get("department"),
            "default_weight_set_id": balance["defaultWeightSetId"],
            "used_nominals_g": balance["usedNominals"],
            "ranges": [
                {"max_g": item["maxValueG"], "division_mg": item["divisionMg"],
                 "weight_set_id": item["weightSetId"],
                 "nominals_g": [weight["nominalG"] for weight in item["usedWeights"]]}
                for item in balance["ranges"]
            ],
        }
        for balance in balances_service.list_balances(
            request.db, include_disabled=False)
    ]
    return 200, {"items": items}


def weight_sets(request: Request) -> tuple[int, dict]:
    items = [
        {
            "id": weight_set["id"],
            "name": weight_set["setNo"],
            "calibration_due_on": weight_set["calibrationDueOn"],
            "calibration_expired": weight_set["calibrationExpired"],
            "item_count": len(weight_set["items"]),
            "nominals_g": [item["nominalG"] for item in weight_set["items"]],
        }
        for weight_set in balances_service.list_weight_sets(
            request.db, include_disabled=False)
    ]
    return 200, {"items": items}
