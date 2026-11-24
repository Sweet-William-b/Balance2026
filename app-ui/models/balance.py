"""天平台账的数据访问。

★ 天平**停用不删除**（SRS 4.6.3(4)：历史记录不得因清单变更而改变）。
   记录里冻结的是 ``config_snapshot``，所以这里的修改不会影响历史判定。
"""

from __future__ import annotations

from typing import Any

from db import SQLiteDatabase, new_id, now_iso


def find_by_serial(db: SQLiteDatabase, serial_no: str) -> dict | None:
    return db.query_one(
        "SELECT * FROM balance WHERE serial_no = ?", (serial_no,))


def find_by_device_serial(db: SQLiteDatabase, device_serial: str) -> dict | None:
    return db.query_one(
        "SELECT * FROM balance WHERE device_serial = ?", (device_serial,))


def find_by_id(db: SQLiteDatabase, balance_id: str) -> dict | None:
    return db.query_one("SELECT * FROM balance WHERE id = ?", (balance_id,))


def list_all(db: SQLiteDatabase, *, include_disabled: bool = True) -> list[dict]:
    clause = "" if include_disabled else "WHERE status = 'active'"
    return db.query(
        f"SELECT * FROM balance {clause} ORDER BY serial_no")


def ranges_of(db: SQLiteDatabase, balance_id: str) -> list[dict]:
    return db.query(
        "SELECT * FROM balance_range WHERE balance_id = ? ORDER BY range_index",
        (balance_id,),
    )


def insert(
    db: SQLiteDatabase,
    *,
    serial_no: str,
    model: str | None,
    department: str | None,
    range_type: str,
    status: str,
    rule_version: str,
    note: str | None = None,
    device_serial: str | None = None,
    internal_calibration_method: str | None = None,
    stability_marker: str | None = None,
    default_weight_set_id: str | None = None,
    template_id: str | None = None,
    created_by: str | None = None,
) -> str:
    balance_id = new_id()
    db.execute(
        "INSERT INTO balance (id, serial_no, model, department, range_type, status, "
        "rule_version, note, device_serial, internal_calibration_method, "
        "default_weight_set_id, template_id, stability_marker, created_at, created_by) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (balance_id, serial_no, model, department, range_type, status,
         rule_version, note, device_serial, internal_calibration_method,
         default_weight_set_id, template_id, stability_marker or "unspecified", now_iso(), created_by),
    )
    return balance_id


def update(
    db: SQLiteDatabase,
    balance_id: str,
    *,
    model: str | None = None,
    department: str | None = None,
    range_type: str | None = None,
    rule_version: str | None = None,
    note: str | None = None,
    device_serial: str | None = None,
    internal_calibration_method: str | None = None,
    stability_marker: str | None = None,
    default_weight_set_id: str | None = None,
    template_id: str | None = None,
    updated_by: str | None = None,
) -> None:
    sets: list[str] = []
    params: list[Any] = []
    for column, value in (
        ("model", model), ("department", department),
        ("range_type", range_type), ("rule_version", rule_version),
        ("note", note), ("device_serial", device_serial),
        ("internal_calibration_method", internal_calibration_method),
        ("default_weight_set_id", default_weight_set_id),
        ("template_id", template_id), ("stability_marker", stability_marker),
    ):
        if value is not None:
            sets.append(f"{column} = ?")
            params.append(value)
    if not sets:
        return
    sets.extend(["updated_at = ?", "updated_by = ?"])
    params.extend([now_iso(), updated_by, balance_id])
    db.execute(f"UPDATE balance SET {', '.join(sets)} WHERE id = ?", tuple(params))


def set_status(
    db: SQLiteDatabase,
    balance_id: str,
    *,
    active: bool,
    changed_by: str | None = None,
) -> None:
    if active:
        db.execute(
            "UPDATE balance SET status = 'active', disabled_at = NULL, "
            "disabled_by = NULL, updated_at = ?, updated_by = ? WHERE id = ?",
            (now_iso(), changed_by, balance_id))
    else:
        db.execute(
            "UPDATE balance SET status = 'disabled', disabled_at = ?, "
            "disabled_by = ?, updated_at = ?, updated_by = ? WHERE id = ?",
            (now_iso(), changed_by, now_iso(), changed_by, balance_id))


def insert_range(
    db: SQLiteDatabase,
    *,
    balance_id: str,
    range_index: int,
    max_value_g: float,
    division_mg: float,
    tolerance_pct: float,
    weight_set_id: str | None = None,
) -> str:
    range_id = new_id()
    db.execute(
        "INSERT INTO balance_range (id, balance_id, range_index, max_value_g, "
        "division_mg, tolerance_pct, weight_set_id, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (range_id, balance_id, range_index, max_value_g, division_mg,
         tolerance_pct, weight_set_id, now_iso()),
    )
    return range_id


def update_range(
    db: SQLiteDatabase,
    range_id: str,
    *,
    max_value_g: float,
    division_mg: float,
    tolerance_pct: float,
    weight_set_id: str | None = None,
) -> None:
    db.execute(
        "UPDATE balance_range SET max_value_g = ?, division_mg = ?, "
        "tolerance_pct = ?, weight_set_id = ?, updated_at = ? WHERE id = ?",
        (max_value_g, division_mg, tolerance_pct, weight_set_id, now_iso(), range_id),
    )


def delete_range(db: SQLiteDatabase, range_id: str) -> None:
    db.execute("DELETE FROM balance_range WHERE id = ?", (range_id,))


def delete_ranges(db: SQLiteDatabase, balance_id: str) -> None:
    """删除某台天平的全部量程（改配置时先删后插；历史记录靠快照保护）。"""
    db.execute(
        "DELETE FROM balance_range_used_weight WHERE range_id IN "
        "(SELECT id FROM balance_range WHERE balance_id = ?)", (balance_id,))
    db.execute("DELETE FROM balance_range WHERE balance_id = ?", (balance_id,))


def range_used_weights_of(db: SQLiteDatabase, range_id: str) -> list[dict]:
    return db.query(
        "SELECT ruw.position, wi.id AS weight_item_id, wi.nominal_g, wi.item_no "
        "FROM balance_range_used_weight ruw "
        "JOIN weight_item wi ON wi.id = ruw.weight_item_id "
        "WHERE ruw.range_id = ? ORDER BY ruw.position", (range_id,))


def replace_range_used_weights(db: SQLiteDatabase, range_id: str,
                               weight_item_ids: list[str]) -> None:
    db.execute("DELETE FROM balance_range_used_weight WHERE range_id = ?", (range_id,))
    for position, item_id in enumerate(weight_item_ids, start=1):
        db.execute(
            "INSERT INTO balance_range_used_weight (range_id, position, weight_item_id) "
            "VALUES (?, ?, ?)", (range_id, position, item_id))


def used_weights_of(db: SQLiteDatabase, balance_id: str) -> list[dict]:
    return db.query(
        "SELECT buw.position, wi.id AS weight_item_id, wi.nominal_g, wi.item_no "
        "FROM balance_used_weight buw "
        "JOIN weight_item wi ON wi.id = buw.weight_item_id "
        "WHERE buw.balance_id = ? ORDER BY buw.position",
        (balance_id,),
    )


def replace_used_weights(
    db: SQLiteDatabase, balance_id: str, weight_item_ids: list[str],
) -> None:
    db.execute("DELETE FROM balance_used_weight WHERE balance_id = ?", (balance_id,))
    for position, item_id in enumerate(weight_item_ids, start=1):
        db.execute(
            "INSERT INTO balance_used_weight (balance_id, position, weight_item_id) "
            "VALUES (?, ?, ?)",
            (balance_id, position, item_id),
        )
