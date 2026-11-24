"""砝码套装的数据访问。

BR-05：砝码唯一号标识**一整盒**足以完成校验的砝码套装，不对应盒内单个砝码。
"""

from __future__ import annotations

from db import SQLiteDatabase, new_id, now_iso


def find_by_set_no(db: SQLiteDatabase, set_no: str) -> dict | None:
    return db.query_one("SELECT * FROM weight_set WHERE set_no = ?", (set_no,))


def find_by_id(db: SQLiteDatabase, set_id: str) -> dict | None:
    return db.query_one("SELECT * FROM weight_set WHERE id = ?", (set_id,))


def list_all(db: SQLiteDatabase, *, include_disabled: bool = True) -> list[dict]:
    clause = "" if include_disabled else "WHERE status = 'active'"
    return db.query(f"SELECT * FROM weight_set {clause} ORDER BY set_no")


def items_of(db: SQLiteDatabase, set_id: str) -> list[dict]:
    return db.query(
        "SELECT * FROM weight_item WHERE weight_set_id = ? ORDER BY nominal_g DESC",
        (set_id,),
    )


def insert_set(
    db: SQLiteDatabase,
    *,
    set_no: str,
    status: str = "active",
    note: str | None = None,
    calibration_due_on: str | None = None,
    created_by: str | None = None,
) -> str:
    set_id = new_id()
    db.execute(
        "INSERT INTO weight_set (id, set_no, status, note, calibration_due_on, created_at, created_by) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (set_id, set_no, status, note, calibration_due_on, now_iso(), created_by),
    )
    return set_id


def insert_item(
    db: SQLiteDatabase,
    *,
    set_id: str,
    nominal_g: float,
    item_no: str | None = None,
) -> str:
    item_id = new_id()
    db.execute(
        "INSERT INTO weight_item (id, weight_set_id, item_no, nominal_g, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (item_id, set_id, item_no, nominal_g, now_iso()),
    )
    return item_id


def set_status(db: SQLiteDatabase, set_id: str, *, active: bool,
               changed_by: str | None = None) -> None:
    if active:
        db.execute(
            "UPDATE weight_set SET status = 'active', disabled_at = NULL, "
            "disabled_by = NULL, updated_at = ?, updated_by = ? WHERE id = ?",
            (now_iso(), changed_by, set_id))
    else:
        db.execute(
            "UPDATE weight_set SET status = 'disabled', disabled_at = ?, "
            "disabled_by = ?, updated_at = ?, updated_by = ? WHERE id = ?",
            (now_iso(), changed_by, now_iso(), changed_by, set_id))


def update_set(db: SQLiteDatabase, set_id: str, *, note: str | None = None,
               calibration_due_on: str | None = None, updated_by: str | None = None) -> None:
    if note is None and calibration_due_on is None:
        return
    db.execute(
        "UPDATE weight_set SET note = COALESCE(?, note), "
        "calibration_due_on = CASE WHEN ? IS NULL THEN calibration_due_on ELSE NULLIF(?, '') END, "
        "updated_at = ?, updated_by = ? WHERE id = ?",
        (note, calibration_due_on, calibration_due_on, now_iso(), updated_by, set_id))


def delete_items(db: SQLiteDatabase, set_id: str) -> None:
    """删除某套装的砝码标称值（改配置时先删后插；历史记录靠快照保护）。"""
    db.execute("DELETE FROM weight_item WHERE weight_set_id = ?", (set_id,))
