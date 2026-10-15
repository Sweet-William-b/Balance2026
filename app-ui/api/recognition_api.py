"""识别相关接口（导入视频 → 跑识别 → 取结果）。

★ 这些接口原本直接写在 server.py 里，现在搬到这里，
  这样**所有** ``/api/*`` 都走同一张路由表和同一道权限门。

识别任务绑定到有所有者的持久化草稿；runId 用于隔离轮询和结果。
"""

from __future__ import annotations

import job
import picker
from db import DatabaseError

from .request import Request


def health(request: Request) -> tuple[int, dict]:
    """服务自检。公开接口。"""
    return 200, {
        "ok": True,
        "step": 4,
        "ui_dir": str(picker.HERE / "ui") if hasattr(picker, "HERE") else "",
        "runs_dir": str(job.RUNS_DIR),
        "engine": str(picker.ENGINE_ROOT),
        "authenticated": request.actor is not None,
    }


def pick(request: Request) -> tuple[int, dict]:
    """弹出原生文件对话框，返回选中视频的信息与预计耗时。

    ⚠️ 这是一个**会阻塞的 GET**（等用户选文件，最长 5 分钟）。
       服务的线程模型是每请求一线程，所以阻塞期间其它请求照常响应。
    """
    try:
        chosen = picker.choose_video()
    except picker.VideoError as exc:
        return 500, {"error": "dialog_failed", "message": str(exc)}

    if not chosen:
        return 200, {"ok": False, "cancelled": True}

    try:
        info = picker.describe(chosen)
    except picker.VideoError as exc:
        return 400, {"error": "bad_video", "message": str(exc), "path": chosen}

    return 200, info


def run(request: Request) -> tuple[int, dict]:
    from services import recognition
    task = recognition.start(request.db, request.actor, request.body)
    return 202, {"ok": True, "status": task.status, "runId": task.id,
                 "recordId": task.record_id, "video": task.video,
                 "duration": task.video_info.get("duration"), "output_dir": str(task.output_dir)}


def stop(request: Request) -> tuple[int, dict]:
    from services import recognition
    stopped = recognition.stop(request.db, request.actor, request.get("runId"))
    return 200, {"ok": stopped, "stopped": stopped}


def poll(request: Request) -> tuple[int, dict]:
    from services import recognition
    return 200, recognition.poll(request.db, request.actor, request.q("runId"),
        max(0, request.q_int("event", 0) or 0), max(0, request.q_int("stream", 0) or 0))


def result(request: Request) -> tuple[int, dict]:
    from services import recognition
    return 200, recognition.result(request.db, request.actor, request.q("runId"))
