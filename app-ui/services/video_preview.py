"""已选视频与识别任务的播放权限；不接受 URL 中传入任意文件路径。"""
import secrets
import threading
import time
from pathlib import Path

from models import tasks as task_model
from services import media
from services.errors import ForbiddenError, NotFoundError
from services.security import has_permission

_grants = {}
_lock = threading.Lock()
_LIFETIME = 24 * 60 * 60
_MAX_GRANTS = 256


def _require_operator(actor):
    if not actor or not has_permission(actor.get("role", ""), "verification.create"):
        raise ForbiddenError("没有查看所选视频的权限")


def register(actor, path):
    _require_operator(actor)
    path = Path(path).resolve()
    if path.suffix.lower() not in media.VIDEO_MIME or not path.is_file():
        raise NotFoundError("所选视频不存在")
    now = time.monotonic()
    token = secrets.token_urlsafe(32)
    with _lock:
        for key in list(_grants):
            if _grants[key][2] <= now:
                del _grants[key]
        while len(_grants) >= _MAX_GRANTS:
            del _grants[next(iter(_grants))]
        _grants[token] = (actor["id"], path, now + _LIFETIME)
    return f"/api/video-previews/{token}/video"


def selected_video(actor, token):
    _require_operator(actor)
    with _lock:
        grant = _grants.get(token)
    if not grant or grant[2] <= time.monotonic():
        raise NotFoundError("视频预览已失效，请重新选择视频")
    if grant[0] != actor["id"]:
        raise ForbiddenError("不能查看其他人员所选的视频")
    path = grant[1]
    if not path.is_file():
        raise NotFoundError("所选视频已被移动或删除")
    return {"path": path, "name": path.name, "sizeBytes": path.stat().st_size,
            "mime": media.mime_for(path)}


def task_video(db, actor, task_id):
    _require_operator(actor)
    task = task_model.find(db, task_id)
    if not task:
        raise NotFoundError("识别任务不存在")
    if task["user_id"] != actor["id"]:
        raise ForbiddenError("不能查看其他人员的任务视频")
    row = task_model.video_file_of(db, task_id)
    if not row:
        raise NotFoundError("任务未关联视频")
    path = media._safe_path(db, row)
    return {"path": path, "name": path.name, "sizeBytes": path.stat().st_size,
            "mime": media.mime_for(path, row.get("mime"))}
