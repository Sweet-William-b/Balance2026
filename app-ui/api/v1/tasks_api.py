"""v1 识别任务接口。

    POST /api/v1/tasks          手机 multipart 上传（服务层拦截，见 server.py）
    POST /api/v1/tasks/local    网页本地文件入队（同机快速路径，source=web）
    GET  /api/v1/tasks          分页查询授权任务
    GET  /api/v1/tasks/{id}     任务进度与关联记录

★ 网页与手机共用同一张 recognition_task 表、同一个工作线程、同一条记录流程。
"""

from __future__ import annotations

from pathlib import Path

from services import tasks as tasks_service
from services.errors import (
    UnsupportedMediaTypeError,
    ValidationError,
)

from . import guard, upload
from ..request import Request


def _require_field(fields: dict, name: str) -> str:
    value = (fields.get(name) or "").strip()
    if not value:
        raise ValidationError(f"缺少必填字段：{name}")
    return value


def _boundary(content_type: str) -> str:
    if "multipart/form-data" not in (content_type or "").lower():
        raise UnsupportedMediaTypeError("请使用 multipart/form-data 上传视频")
    for part in content_type.split(";"):
        part = part.strip()
        if part.lower().startswith("boundary="):
            return part.split("=", 1)[1].strip().strip('"')
    raise ValidationError("multipart 请求缺少 boundary")


def upload_task(request: Request, handler) -> tuple[int, dict]:
    """``POST /api/v1/tasks`` 的 multipart 分支（由 server.py 调用）。"""
    guard.require(request, "task:create")
    boundary = _boundary(handler.headers.get("Content-Type", ""))
    form = upload.parse_form(
        handler, boundary=boundary,
        max_file_size=tasks_service.MAX_FILE_SIZE_BYTES)

    fields = form["fields"]
    file_info = form["file"]
    source = (fields.get("source") or "").strip()
    if source != "mobile":
        Path(file_info["path"]).unlink(missing_ok=True)
        raise ValidationError("手机上传的 source 必须是 mobile")

    try:
        task, _created = tasks_service.create_upload_task(
            request.db,
            actor=request.actor,
            client_request_id=_require_field(fields, "client_request_id"),
            balance_id=_require_field(fields, "balance_id"),
            weight_set_id=_require_field(fields, "weight_set_id"),
            department=_require_field(fields, "department"),
            video_start_time=_require_field(fields, "video_start_time"),
            temp_path=file_info["path"],
            original_name=file_info["filename"],
            size_bytes=int(file_info["size"]),
            collection_context=fields.get("collection_context"),
        )
    finally:
        Path(file_info["path"]).unlink(missing_ok=True)

    return 201, tasks_service.task_payload(task)


def create_local(request: Request) -> tuple[int, dict]:
    """网页本地文件任务：只允许本机调用，避免远程传路径读服务器文件。"""
    guard.require(request, "task:create")
    if not (request.is_local or request.is_same_host):
        raise ValidationError("本地文件任务只能在本机创建")

    task, _created = tasks_service.create_local_task(
        request.db,
        actor=request.actor,
        client_request_id=request.need_str("client_request_id",
                                           label="client_request_id"),
        balance_id=request.need_str("balance_id", label="balance_id"),
        weight_set_id=request.need_str("weight_set_id", label="weight_set_id"),
        department=request.need_str("department", label="department"),
        video_start_time=request.get("video_start_time"),
        video_path=request.need_str("video_path", label="video_path"),
    )
    return 201, tasks_service.task_payload(task)


def list_tasks(request: Request) -> tuple[int, dict]:
    guard.require(request, "task:read")
    return 200, tasks_service.list_tasks(
        request.db,
        actor=request.actor,
        page=request.q_int("page", 1) or 1,
        page_size=request.q_int("page_size", 20) or 20,
        status=request.q("status") or None,
    )


def get_task(request: Request) -> tuple[int, dict]:
    guard.require(request, "task:read")
    return 200, tasks_service.get_task(
        request.db, actor=request.actor, task_id=request.path_param("id"))


def finalize(request: Request) -> tuple[int, dict]:
    guard.require(request, "task:create")
    payload = tasks_service.finalize_task(
        request.db,
        actor=request.actor,
        task_id=request.path_param("id"),
        video_start_time=request.need_str(
            "video_start_time", label="video_start_time"),
    )
    return 200, payload


def cancel(request: Request) -> tuple[int, dict]:
    guard.require(request, "task:create")
    payload = tasks_service.cancel_task(request.db, actor=request.actor,
                                        task_id=request.path_param("id"))
    return (202 if payload.get("cancel_requested") else 200), payload


def requires_multipart(request: Request) -> tuple[int, dict]:
    """JSON 打到 POST /tasks：协议只接受 multipart。"""
    guard.require(request, "task:create")
    raise UnsupportedMediaTypeError("请使用 multipart/form-data 上传视频")
