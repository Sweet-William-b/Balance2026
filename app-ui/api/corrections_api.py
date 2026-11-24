"""受控更正接口。

    POST /api/records/{id}/corrections      检测人员申请更正
    GET  /api/corrections?status=pending     复核人员查看申请
    POST /api/corrections/{id}/approve       复核人员批准
    POST /api/corrections/{id}/reject        复核人员拒绝
"""

from __future__ import annotations

from services import verification as verification_service

from .request import Request


def request_correction(request: Request) -> tuple[int, dict]:
    payload = verification_service.request_correction(
        request.db,
        actor=request.actor,
        record_id=request.path_param("id"),
        reason=request.get("reason"),
        changes=request.get("changes") or {},
        expected_version=request.get("versionNo"),
        client_ip=request.client_ip,
    )
    return 201, {"ok": True, "correction": payload}


def list_corrections(request: Request) -> tuple[int, dict]:
    limit = max(1, min(request.q_int("limit", 50) or 50, 100))
    offset = max(0, request.q_int("offset", 0) or 0)
    status = (request.q("status") or "pending").strip()
    payload = verification_service.list_corrections(
        request.db,
        actor=request.actor,
        status=None if status == "all" else status,
        limit=limit,
        offset=offset,
    )
    return 200, {"ok": True, **payload}


def detail(request: Request) -> tuple[int, dict]:
    payload = verification_service.correction_detail(
        request.db, actor=request.actor, correction_id=request.path_param("id"))
    return 200, {"ok": True, **payload}


def approve(request: Request) -> tuple[int, dict]:
    payload = verification_service.decide_correction(
        request.db,
        actor=request.actor,
        correction_id=request.path_param("id"),
        approve=True,
        note=request.get("note"),
        client_ip=request.client_ip,
    )
    return 200, {"ok": True, **payload}


def reject(request: Request) -> tuple[int, dict]:
    payload = verification_service.decide_correction(
        request.db,
        actor=request.actor,
        correction_id=request.path_param("id"),
        approve=False,
        note=request.get("note"),
        client_ip=request.client_ip,
    )
    return 200, {"ok": True, "correction": payload}
