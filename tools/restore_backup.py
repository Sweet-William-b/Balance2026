"""将官方数据库备份和附件清单恢复到新目录；拒绝覆盖已有目录。"""
import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app-ui"))
from db import connect


def digest_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def restore_backup(database, manifest, destination):
    database, manifest, destination = map(lambda p: Path(p).resolve(), (database, manifest, destination))
    if destination.exists():
        raise ValueError("恢复目录已存在；请指定全新目录，防止覆盖现用数据")
    if not database.is_file() or not manifest.is_file():
        raise ValueError("数据库备份或附件清单不存在")
    wal = database.with_name(database.name + "-wal")
    if wal.exists() and wal.stat().st_size:
        raise ValueError("请使用官方在线备份文件，不直接复制正在使用的数据库")
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    validated = []
    for item in payload["items"]:
        if item.get("status") != "archived":
            raise ValueError(f"备份附件不完整：{item['id']}")
        name = item["archivedName"]
        if Path(name).name != name:
            raise ValueError("备份附件名不合法")
        source = manifest.parent / "files" / name
        fallback_folder = "pdf" if item["kind"] == "pdf" else "videos"
        rel = item.get("relativePath") or f"files/{fallback_folder}/{name}"
        target = (destination / rel).resolve()
        if not target.is_relative_to(destination / "files"):
            raise ValueError("附件恢复路径超出受控目录")
        if not source.is_file():
            raise ValueError(f"附件缺失：{name}")
        digest = digest_file(source)
        if item.get("sha256") and digest != item["sha256"]:
            raise ValueError(f"附件校验失败：{name}")
        validated.append((item, source, target, digest))
    destination.mkdir(parents=True)
    shutil.copy2(database, destination / "balance.db")
    db = connect(destination / "balance.db")
    try:
        with db.transaction():
            for item, source, target, digest in validated:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
                db.execute("UPDATE file_object SET abs_path=?, rel_path=?, sha256=? WHERE id=?",
                           (str(target), target.relative_to(destination).as_posix(), digest, item["id"]))
    finally:
        db.close_all()
    return {"database": str(destination / "balance.db"), "files": len(validated)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(restore_backup(args.db, args.manifest, args.destination), ensure_ascii=False))
