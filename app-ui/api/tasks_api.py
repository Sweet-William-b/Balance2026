"""任务队列查询（Web 会话）。

    GET /api/tasks?page=1&page_size=20&status=

检测人员只看自己；复核人员和管理员看全部。任务详情仍走
``/api/v1/tasks/{id}``（手机接口）或本列表。
"""

from __future__ import annotations

from services import tasks as tasks_service

from .request import Request


def list_tasks(request: Request) -> tuple[int, dict]:
    page = max(1, request.q_int("page", 1) or 1)
    page_size = max(1, min(request.q_int("page_size", 20) or 20, 100))
    payload = tasks_service.list_tasks(
        request.db,
        actor=request.actor,
        page=page,
        page_size=page_size,
        status=(request.q("status") or "").strip() or None,
    )
    return 200, {"ok": True, **payload}
