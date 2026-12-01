"""校验记录接口。

    GET  /api/record-options              生成记录用的天平 / 砝码选项
    POST /api/records                     从当前识别结果生成草稿
    GET  /api/records                     记录列表（复核中心 / 我的记录）
    GET  /api/records/trend               历史趋势
    GET  /api/records/{id}                记录详情（九次明细 + 快照 + 版本）
    POST /api/records/{id}/submit         提交复核
    PATCH /api/records/{id}/remark        复核确认前修改备注
    POST /api/records/{id}/confirm        复核确认（锁定）
    POST /api/records/{id}/reject         复核退回（必须填原因）

★ 状态流转与判定在 services/verification.py；本层只做参数校验与异常转换。
"""

from __future__ import annotations

import job
from services import balances as balances_service
from services import verification as verification_service
from services import measurement_review
from services import pdf_archive, pdf_exports
from models import evidence
from services.errors import NotFoundError
import json

from .request import Request


def _list_param(request: Request, name: str) -> list[str]:
    """取可重复或逗号分隔的查询参数。"""
    values: list[str] = []
    for raw in request.query.get(name) or []:
        values.extend(part.strip() for part in raw.split(",") if part.strip())
    return values


def options(request: Request) -> tuple[int, dict]:
    return 200, {"ok": True, **balances_service.record_options(request.db)}


def create(request: Request) -> tuple[int, dict]:
    """从当前已完成的识别结果生成草稿记录。"""
    current = job.current()
    if current is None or current.status != "done" or current.result is None:
        return 409, {
            "error": "no_result",
            "message": "还没有可用的识别结果，请先完整跑一次识别。",
        }

    payload = verification_service.create_from_run(
        request.db,
        actor=request.actor,
        result=current.result.raw,
        video=current.video,
        video_info=current.video_info,
        balance_id=request.get("balanceId"),
        weight_set_id=request.get("weightSetId"),
        department=request.get("department"),
        verified_on=request.get("verifiedOn"),
        remark=request.get("remark"),
        client_ip=request.client_ip,
    )
    return 201, {"ok": True, **payload}


def update_remark(request: Request) -> tuple[int, dict]:
    payload = verification_service.update_record_remark(
        request.db,
        actor=request.actor,
        record_id=request.path_param("id"),
        remark=request.get("remark"),
        client_ip=request.client_ip,
    )
    return 200, {"ok": True, **payload}


def measurements(request: Request) -> tuple[int, dict]:
    payload = measurement_review.edit_measurements(
        request.db, actor=request.actor, record_id=request.path_param("id"),
        edits=request.get("measurements"), reason=request.get("reason"),
        expected_version=request.get("versionNo"), client_ip=request.client_ip)
    return 200, {"ok": True, **payload}


def archive_pdf(request):
    return 201, {"ok": True, "file": pdf_archive.archive(
        request.db, actor=request.actor, record_id=request.path_param("id"),
        version=request.get("versionNo"), data_base64=request.get("dataBase64"), client_ip=request.client_ip)}


def download_pdf(request):
    return 200, {"ok": True, **pdf_archive.download(request.db, actor=request.actor, file_id=request.path_param("id"))}


def export_pdf(request):
    return 201, {"ok": True, **pdf_exports.export(
        request.db, actor=request.actor, record_ids=request.get("recordIds"),
        kind=request.get("kind"), client_ip=request.client_ip)}


def export_history(request):
    limit = max(1, min(request.q_int("limit", 50) or 50, 100))
    offset = max(0, request.q_int("offset", 0) or 0)
    return 200, {"ok": True, **pdf_archive.history(request.db, limit=limit, offset=offset)}


def revision(request):
    record_id = request.path_param("id")
    verification_service.get_record(request.db, record_id, actor=request.actor)
    version = request.path_param("version")
    saved = next((r for r in evidence.revisions(request.db, record_id) if str(r["version_no"]) == version), None)
    if not saved:
        raise NotFoundError("该正式版本未留存")
    return 200, {"ok": True, **json.loads(saved["payload"])}


def list_records(request: Request) -> tuple[int, dict]:
    limit = max(1, min(request.q_int("limit", 50) or 50, 200))
    offset = max(0, request.q_int("offset", 0) or 0)

    payload = verification_service.list_records(
        request.db,
        actor=request.actor,
        statuses=_list_param(request, "status"),
        balance_ids=_list_param(request, "balance"),
        since=request.q("since") or None,
        until=request.q("until") or None,
        results=_list_param(request, "result"),
        own_only=request.q_bool("mine", False),
        display_status=request.q("display_status"),
        limit=limit,
        offset=offset,
    )
    return 200, {"ok": True, **payload}


def detail(request: Request) -> tuple[int, dict]:
    payload = verification_service.get_record(
        request.db, request.path_param("id"), actor=request.actor)
    return 200, {"ok": True, **payload}


def conditions(request: Request) -> tuple[int, dict]:
    payload = verification_service.set_conditions(
        request.db,
        actor=request.actor,
        record_id=request.path_param("id"),
        cleanliness=request.get("cleanliness"),
        level_status=request.get("levelStatus"),
        inner_calib_result=request.get("innerCalibResult"),
        outer_calib_result=request.get("outerCalibResult"),
        abnormal_note=request.get("abnormalNote"),
        client_ip=request.client_ip,
    )
    return 200, {"ok": True, **payload}


def submit(request: Request) -> tuple[int, dict]:
    payload = verification_service.submit_record(
        request.db, actor=request.actor, record_id=request.path_param("id"),
        client_ip=request.client_ip)
    return 200, {"ok": True, **payload}


def verify_operator(request: Request) -> tuple[int, dict]:
    payload = verification_service.verify_operator_manually(
        request.db, actor=request.actor, record_id=request.path_param("id"),
        operator_id=request.get("operatorId"), reason=request.get("reason"),
        expected_version=request.get("versionNo"), client_ip=request.client_ip)
    return 200, {"ok": True, **payload}


def confirm(request: Request) -> tuple[int, dict]:
    payload = verification_service.confirm_record(
        request.db, actor=request.actor, record_id=request.path_param("id"),
        note=request.get("note"), collection_time_checked=request.get("collectionTimeChecked") is True,
        expected_version=request.get("versionNo"), client_ip=request.client_ip)
    return 200, {"ok": True, **payload}


def reject(request: Request) -> tuple[int, dict]:
    payload = verification_service.reject_record(
        request.db, actor=request.actor, record_id=request.path_param("id"),
        reason=request.need_str("reason", label="退回原因"),
        expected_version=request.get("versionNo"), client_ip=request.client_ip)
    return 200, {"ok": True, **payload}


def trend(request: Request) -> tuple[int, dict]:
    payload = verification_service.trend(
        request.db,
        actor=request.actor,
        balance_id=request.q("balance") or "",
        nominal_g=request.q("nominal"),
        since=request.q("since") or None,
        until=request.q("until") or None,
    )
    return 200, {"ok": True, **payload}


def nominals(request: Request) -> tuple[int, dict]:
    """某台天平在已确认记录里出现过的砝码标称值（趋势页筛选用）。"""
    payload = verification_service.nominals_of(
        request.db, actor=request.actor,
        balance_id=request.q("balance") or "")
    return 200, {"ok": True, **payload}
