"""记录模板的数据访问。"""

from __future__ import annotations

from db import SQLiteDatabase, new_id, now_iso


def find_by_id(db: SQLiteDatabase, template_id: str) -> dict | None:
    return db.query_one("SELECT * FROM record_template WHERE id = ?", (template_id,))


def find_by_code(db: SQLiteDatabase, code: str) -> dict | None:
    return db.query_one("SELECT * FROM record_template WHERE code = ?", (code,))


def list_all(db: SQLiteDatabase) -> list[dict]:
    return db.query(
        "SELECT * FROM record_template ORDER BY status = 'disabled', name")


def version_of(db: SQLiteDatabase, template_id: str, version_no: int) -> dict | None:
    return db.query_one(
        "SELECT * FROM record_template_version WHERE template_id = ? AND version_no = ?",
        (template_id, version_no))


def latest_version(db: SQLiteDatabase, template_id: str) -> dict | None:
    return db.query_one(
        "SELECT * FROM record_template_version WHERE template_id = ? "
        "ORDER BY version_no DESC LIMIT 1", (template_id,))


def insert(db: SQLiteDatabase, *, code: str, name: str, schema_json: str,
           actor_id: str | None) -> str:
    template_id = new_id()
    at = now_iso()
    with db.transaction():
        db.execute(
            "INSERT INTO record_template (id, code, name, status, current_version, "
            "created_at, created_by, updated_at, updated_by) "
            "VALUES (?, ?, ?, 'active', 1, ?, ?, ?, ?)",
            (template_id, code, name, at, actor_id, at, actor_id))
        db.execute(
            "INSERT INTO record_template_version (id, template_id, version_no, "
            "schema_json, published_at, published_by) VALUES (?, ?, 1, ?, ?, ?)",
            (new_id(), template_id, schema_json, at, actor_id))
    return template_id


def save_new_version(db: SQLiteDatabase, template_id: str, *,
                     name: str, schema_json: str, actor_id: str | None) -> int:
    row = find_by_id(db, template_id)
    if row is None:
        raise LookupError("模板不存在")
    version_no = int(row["current_version"]) + 1
    at = now_iso()
    with db.transaction():
        db.execute(
            "UPDATE record_template SET name = ?, current_version = ?, "
            "updated_at = ?, updated_by = ? WHERE id = ?",
            (name, version_no, at, actor_id, template_id))
        db.execute(
            "INSERT INTO record_template_version (id, template_id, version_no, "
            "schema_json, published_at, published_by) VALUES (?, ?, ?, ?, ?, ?)",
            (new_id(), template_id, version_no, schema_json, at, actor_id))
    return version_no


def set_status(db: SQLiteDatabase, template_id: str, *, active: bool,
               actor_id: str | None) -> None:
    db.execute(
        "UPDATE record_template SET status = ?, updated_at = ?, updated_by = ? "
        "WHERE id = ?",
        ("active" if active else "disabled", now_iso(), actor_id, template_id))
