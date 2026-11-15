"""识别相关接口（导入视频 → 跑识别 → 取结果）。

★ 这些接口原本直接写在 server.py 里，现在搬到这里，
  这样**所有** ``/api/*`` 都走同一张路由表和同一道权限门。

对外的路径与响应形状保持不变，前端不用改。
"""

from __future__ import annotations

import job
import picker
from services import video_preview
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

    info["preview_url"] = video_preview.register(request.actor, info["path"])
    return 200, info


def run(request: Request) -> tuple[int, dict]:
    """启动识别。返回 202 —— 识别在后台线程里跑，界面靠 /api/poll 跟进。"""
    video = request.need_str("video", label="视频路径")

    try:
        info = picker.probe_video(video)      # 服务端自己核一遍，不信任客户端
    except picker.VideoError as exc:
        return 400, {"error": "bad_video", "message": str(exc)}

    try:
        started = job.start(
            info["path"],
            max_seconds=request.get("max_seconds"),
            skip_asr=bool(request.get("skip_asr")),
            duration=info["duration"],
            video_info=info,
        )
    except RuntimeError as exc:
        return 409, {"error": "busy", "message": str(exc)}

    return 202, {
        "ok": True,
        "status": started.status,
        "video": info["path"],
        "duration": info["duration"],
        "output_dir": str(started.output_dir),
    }


def stop(request: Request) -> tuple[int, dict]:
    stopped = job.stop_current()
    return 200, {"ok": stopped, "stopped": stopped}


def poll(request: Request) -> tuple[int, dict]:
    """增量取回进度 / 日志 / OCR 文字流。"""
    event_index = request.q_int("event", 0) or 0
    stream_index = request.q_int("stream", 0) or 0

    current = job.current()
    if current is None:
        return 200, {
            "status": "idle", "event_total": 0, "stream_total": 0,
            "events": [], "stream": [], "progress": None,
            "error": None, "result_ready": False,
        }
    return 200, current.poll(event_index, stream_index)


def result(request: Request) -> tuple[int, dict]:
    """最近一次运行的结构化结果。

    ⚠️ 结果目前只在内存里，服务重启就没了 —— 这要等 P3（记录持久化）才解决。
    """
    current = job.current()
    if current is None:
        return 404, {"error": "no_run", "message": "还没有运行过识别。"}
    if current.status == "running":
        return 409, {"error": "running", "message": "识别还在进行中，请等它结束。"}
    if current.status != "done":
        return 409, {"error": "no_result",
                     "message": f"本次运行状态为 {current.status}，没有可用结果。"}

    payload = current.to_result()
    if payload is None:
        return 500, {"error": "no_result", "message": "结果文件缺失或无法解析。"}
    return 200, payload
