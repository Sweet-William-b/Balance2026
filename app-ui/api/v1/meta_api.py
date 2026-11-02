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
            "item_count": len(weight_set.get("items") or []),
        }
        for weight_set in balances_service.list_weight_sets(
            request.db, include_disabled=False)
    ]
    return 200, {"items": items}
