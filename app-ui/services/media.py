"""原始视频的读取、鉴权与元数据。

★ 前端永远拿不到绝对路径；这里只把安全解析后的 Path 交给 server.py 流式输出。
★ 可见性复用记录规则：复核人员看全部，检测人员只看自己的，管理员不看。
"""

from __future__ import annotations

import math
from pathlib import Path

from db import SQLiteDatabase
from models import verification as vmodel
from services.errors import ConflictError, ForbiddenError, NotFoundError
from services.security import has_permission

VIDEO_MIME = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mov": "video/quicktime",
}


def mime_for(path: Path, fallback: str | None = None) -> str:
    suffix = Path(path).suffix.lower()
    if suffix in VIDEO_MIME:
        return VIDEO_MIME[suffix]
    return fallback or "application/octet-stream"


def _can_view(actor: dict, record: dict) -> bool:
    if has_permission((actor or {}).get("role", ""), "verification.view_all"):
        return True
    return record.get("operator_id") == (actor or {}).get("id")


def _safe_path(db: SQLiteDatabase, row: dict) -> Path:
    root = (db.path.parent / "files" / "videos").resolve()
    if row.get("rel_path"):
        candidate = (db.path.parent / row["rel_path"]).resolve()
        if not candidate.is_relative_to(root):
            raise NotFoundError("视频路径不合法")
    else:
        candidate = Path(row["abs_path"]).resolve()

    if candidate.suffix.lower() not in VIDEO_MIME:
        raise NotFoundError("不是可播放的视频文件")
    if not candidate.is_file():
        raise NotFoundError("视频文件不存在或已被移动")
    return candidate


def get_video(db: SQLiteDatabase, record_id: str, actor: dict | None) -> dict:
    record = vmodel.find(db, record_id)
    if record is None:
        raise NotFoundError("记录不存在")
    if not _can_view(actor or {}, record):
        raise ForbiddenError("没有查看该记录视频的权限")

    row = vmodel.video_of(db, record_id)
    if row is None:
        raise NotFoundError("这条记录没有关联视频")

    path = _safe_path(db, row)
    size = row.get("size_bytes") or path.stat().st_size
    return {
        "path": path,
        "name": path.name,
        "mime": mime_for(path, row.get("mime")),
        "sizeBytes": int(size),
    }


def record_video_duration(db: SQLiteDatabase, record_id: str) -> float | None:
    from picker import VideoError, probe_video

    row = vmodel.video_of(db, record_id)
    if row is None:
        return None
    try:
        duration = probe_video(_safe_path(db, row))["duration"]
    except (VideoError, NotFoundError, OSError) as exc:
        raise ConflictError("无法核对原视频时长，请恢复可播放的原视频后重试") from exc
    if not math.isfinite(duration) or duration <= 0:
        raise ConflictError("无法读取有效的原视频时长")
    return duration


def metadata(record_id: str, row: dict | None) -> dict | None:
    """记录详情里返回的视频元数据；不解析/暴露路径。"""
    if row is None:
        return None
    path = Path(row["abs_path"])
    size = row.get("size_bytes")
    if size is None and path.is_file():
        size = path.stat().st_size
    return {
        "id": row["id"],
        "name": path.name,
        "sizeBytes": size,
        "mime": mime_for(path, row.get("mime")),
        "url": f"/api/records/{record_id}/video",
    }
