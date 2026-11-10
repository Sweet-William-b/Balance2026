"""视频/附件归档（备份用）。

数据库备份只覆盖 ``balance.db``；视频、PDF 等大文件在 ``data/files/``，
不在 SQLite 里。本模块按 ``file_object`` 清单把它们归档到备份目录：

- 同盘优先硬链接（不额外占用空间）；
- 跨盘自动退化为复制；
- 写一份 ``files.json`` 清单，恢复时按清单核对；
- 源文件缺失不阻塞数据库备份，只记入 missing。

★ 不把文件读进内存；单个文件硬链接/复制，2 GB 视频也安全。
"""

from __future__ import annotations

import json
import os
import shutil
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from db import LOCAL_TZ, SQLiteDatabase
from services.media import mime_for


def archive_video(db: SQLiteDatabase, source: Path) -> dict:
    """把网页本地视频硬链接/复制到 data/files/videos，返回落库信息。

    手机上传的文件本来就在受控目录，直接复用，不重复链接。
    """
    root = (db.path.parent / "files" / "videos").resolve()
    root.mkdir(parents=True, exist_ok=True)
    source = Path(source).resolve()
    if source.parent == root:
        target = source
    else:
        target = root / f"{uuid4().hex}{source.suffix.lower()}"
        try:
            os.link(source, target)                 # 同盘硬链接
        except OSError:
            shutil.copy2(source, target)            # 跨盘复制
    return {
        "path": target,
        "abs_path": str(target),
        "rel_path": target.relative_to(db.path.parent).as_posix(),
        "sizeBytes": target.stat().st_size,
        "mime": mime_for(target),
    }


def media_inventory(db: SQLiteDatabase) -> list[dict]:
    rows = db.query(
        "SELECT id, kind, abs_path, rel_path, size_bytes, sha256, verification_id, version_no "
        "FROM file_object ORDER BY created_at")
    items: list[dict] = []
    for row in rows:
        path = Path(row["abs_path"])
        items.append({
            "id": row["id"],
            "kind": row["kind"],
            "path": path,
            "exists": path.is_file(),
            "sizeBytes": row["size_bytes"],
            "sha256": row["sha256"],
            "verificationId": row["verification_id"],
            "relativePath": row.get("rel_path"),
            "versionNo": row.get("version_no"),
        })
    return items


def media_summary(db: SQLiteDatabase) -> dict:
    items = media_inventory(db)
    present = [item for item in items if item["exists"]]
    return {
        "count": len(items),
        "present": len(present),
        "missing": len(items) - len(present),
        "totalBytes": sum(
            item["sizeBytes"] or (item["path"].stat().st_size if item["exists"] else 0)
            for item in items),
    }


def archive_files(db: SQLiteDatabase, destination: Path) -> dict:
    """把 file_object 指向的文件归档到 destination/files/。"""
    destination = Path(destination)
    folder = destination / "files"
    folder.mkdir(parents=True, exist_ok=True)

    manifest = []
    copied = 0
    missing = 0

    for item in media_inventory(db):
        source = item["path"]
        entry = {
            "id": item["id"],
            "kind": item["kind"],
            "originalName": source.name,
            "sizeBytes": item["sizeBytes"],
            "sha256": item["sha256"],
            "verificationId": item["verificationId"],
            "relativePath": item["relativePath"],
            "versionNo": item["versionNo"],
        }
        if not item["exists"]:
            entry["status"] = "missing"
            missing += 1
            manifest.append(entry)
            continue

        suffix = source.suffix.lower()
        target = folder / f"{item['id']}{suffix}"
        try:
            if target.exists():
                target.unlink()
            os.link(source, target)                 # 同盘硬链接
            entry["method"] = "hardlink"
        except OSError:
            shutil.copy2(source, target)            # 跨盘复制
            entry["method"] = "copy"
        entry["status"] = "archived"
        entry["archivedName"] = target.name
        entry["sizeBytes"] = target.stat().st_size
        copied += 1
        manifest.append(entry)

    payload = {
        "createdAt": datetime.now(LOCAL_TZ).isoformat(timespec="seconds"),
        "source": str(db.path),
        "items": manifest,
    }
    manifest_path = destination / "files.json"
    manifest_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "dir": str(destination),
        "manifest": str(manifest_path),
        "copied": copied,
        "missing": missing,
        "count": len(manifest),
        "totalBytes": sum(
            item.get("sizeBytes") or 0 for item in manifest
            if item.get("status") == "archived"),
    }
