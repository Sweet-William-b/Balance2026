"""数据库备份接口（NFR-REL-02）。

    GET  /api/backups    备份文件列表 + 数据库信息
    POST /api/backups    立即做一次一致性备份

★ 本轮**不提供**一键恢复：恢复要停服务、替换库文件并处理 -wal/-shm，
  在浏览器里点一下就能覆盖生产库，风险远大于收益。页面给出的是受控操作步骤。
★ 备份走 SQLite 的在线备份 API（``db.backup_to``），不是复制文件 ——
  数据可能在 WAL 里，直接复制会得到空库。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from db import LOCAL_TZ, backup, backup_dir_for, current_version
from services import audit
from services import files as files_service

from .request import Request


def _describe(path: Path) -> dict:
    stat = path.stat()
    return {
        "name": path.name,
        "sizeBytes": stat.st_size,
        "modifiedAt": datetime.fromtimestamp(stat.st_mtime, LOCAL_TZ).isoformat(
            timespec="seconds"),
    }


def _db_info(db) -> dict:
    path = db.path
    exists = path.is_file()
    return {
        "path": str(path),
        "exists": exists,
        "version": current_version(db),
        "sizeBytes": path.stat().st_size if exists else 0,
        "backend": db.backend,
    }


def list_backups(request: Request) -> tuple[int, dict]:
    db = request.db
    folder = backup_dir_for(db)
    items: list[dict] = []
    if folder.is_dir():
        items = sorted(
            (_describe(p) for p in folder.glob("*.db")),
            key=lambda item: item["modifiedAt"],
            reverse=True,
        )
    return 200, {
        "ok": True,
        "db": _db_info(db),
        "dir": str(folder),
        "items": items,
        "files": files_service.media_summary(db),
    }


def create_backup(request: Request) -> tuple[int, dict]:
    db = request.db
    include_files = bool(request.get("includeFiles"))
    destination = backup(db, tag="manual")
    item = _describe(destination)

    file_result = None
    if include_files:
        # 使用数据库备份自身的文件索引，避免并发上传使附件清单超前于数据库。
        from db import connect
        snapshot = connect(destination)
        try:
            file_result = files_service.archive_files(
                snapshot, destination.parent / (destination.stem + ".files"))
        finally:
            snapshot.close_all()

    audit.record(
        db,
        action="config_change",
        actor=request.actor,
        target_type="backup",
        target_id=item["name"],
        after={"sizeBytes": item["sizeBytes"],
               "includeFiles": include_files,
               "archivedFiles": file_result["copied"] if file_result else 0},
        detail=("手工备份数据库 + 视频/附件归档"
                if include_files else "手工备份数据库"),
        client_ip=request.client_ip,
    )

    return 201, {
        "ok": True,
        "item": item,
        "db": _db_info(db),
        "files": file_result or files_service.media_summary(db),
        "includeFiles": include_files,
    }
