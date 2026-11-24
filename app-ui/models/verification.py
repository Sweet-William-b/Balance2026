"""校验记录、九次明细、配置快照、版本痕迹的数据访问。

★ 只写 SQL，不做业务判断：
    "能不能提交""算不算合格" 在 ``services/verification.py``。
★ 审计/版本/快照在数据库层有触发器挡改删（见 db/triggers.sqlite.sql），
   所以这个模块**没有**它们的 UPDATE / DELETE 函数。
"""

from __future__ import annotations

from typing import Any, Sequence

from db import SQLiteDatabase, now_iso


# --------------------------------------------------------------------------- #
# 校验记录主表
# --------------------------------------------------------------------------- #
def insert(
    db: SQLiteDatabase,
    *,
    verification_id: str,
    record_no: str,
    status: str,
    version_no: int,
    balance_id: str | None,
    weight_set_id: str | None,
    department: str | None,
    operator_id: str | None,
    video_file_id: str | None,
    video_started_at: str | None,
    verified_on: str,
    time_status: str | None,
    overall_result: str | None,
    remark: str,
    created_at: str,
    created_by: str | None,
    operator_identity_status: str | None = None,
    video_operator_no: str | None = None,
    template_id: str | None = None,
    template_version: int | None = None,
    template_snapshot: str | None = None,
) -> str:
    db.execute(
        "INSERT INTO verification (id, record_no, status, version_no, balance_id, "
        "weight_set_id, department, operator_id, video_file_id, video_started_at, "
        "verified_on, time_status, overall_result, release_status, remark, "
        "operator_identity_status, video_operator_no, "
        "template_id, template_version, template_snapshot, "
        "created_at, created_by, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (verification_id, record_no, status, version_no, balance_id, weight_set_id,
         department, operator_id, video_file_id, video_started_at, verified_on,
         time_status, overall_result, remark, operator_identity_status,
         video_operator_no, template_id, template_version, template_snapshot,
         created_at, created_by, created_at),
    )
    return verification_id


def mark_submitted(
    db: SQLiteDatabase,
    verification_id: str,
    *,
    at: str,
    by: str | None,
    version_no: int,
) -> None:
    db.execute(
        "UPDATE verification SET status = 'pending_review', version_no = ?, "
        "submitted_at = ?, submitted_by = ?, operator_signed_at = ?, "
        "updated_at = ? WHERE id = ?",
        (version_no, at, by, at, at, verification_id),
    )


def update_remark(
    db: SQLiteDatabase, verification_id: str, *, remark: str,
    version_no: int,
) -> None:
    db.execute(
        "UPDATE verification SET remark = ?, version_no = ?, updated_at = ? "
        "WHERE id = ?",
        (remark, version_no, now_iso(), verification_id),
    )


def mark_confirmed(
    db: SQLiteDatabase,
    verification_id: str,
    *,
    at: str,
    by: str | None,
    version_no: int,
) -> None:
    db.execute(
        "UPDATE verification SET status = 'confirmed', version_no = ?, "
        "reviewer_id = ?, reviewer_signed_at = ?, reviewed_at = ?, reviewed_by = ?, "
        "locked_at = ?, updated_at = ? WHERE id = ?",
        (version_no, by, at, at, by, at, at, verification_id),
    )


def mark_rejected(
    db: SQLiteDatabase,
    verification_id: str,
    *,
    at: str,
    by: str | None,
    version_no: int,
    reason: str,
) -> None:
    db.execute(
        "UPDATE verification SET status = 'rejected', version_no = ?, "
        "reviewer_id = ?, reviewed_at = ?, reviewed_by = ?, reject_reason = ?, "
        "updated_at = ? WHERE id = ?",
        (version_no, by, at, by, reason, at, verification_id),
    )


def set_results(
    db: SQLiteDatabase,
    verification_id: str,
    *,
    overall_result: str | None,
    release_status: str | None = None,
) -> None:
    db.execute(
        "UPDATE verification SET overall_result = ?, release_status = ?, "
        "updated_at = ? WHERE id = ?",
        (overall_result, release_status, now_iso(), verification_id),
    )


def set_release_status(
    db: SQLiteDatabase, verification_id: str, value: str | None,
) -> None:
    db.execute(
        "UPDATE verification SET release_status = ?, updated_at = ? WHERE id = ?",
        (value, now_iso(), verification_id),
    )


def set_remark(
    db: SQLiteDatabase, verification_id: str, remark: str, *,
    version_no: int | None = None,
) -> None:
    if version_no is None:
        db.execute(
            "UPDATE verification SET remark = ?, updated_at = ? WHERE id = ?",
            (remark, now_iso(), verification_id),
        )
    else:
        db.execute(
            "UPDATE verification SET remark = ?, version_no = ?, updated_at = ? "
            "WHERE id = ?",
            (remark, version_no, now_iso(), verification_id),
        )


def bump_version(db: SQLiteDatabase, verification_id: str, version_no: int) -> None:
    db.execute(
        "UPDATE verification SET version_no = ?, updated_at = ? WHERE id = ?",
        (version_no, now_iso(), verification_id),
    )


def extra_of(db: SQLiteDatabase, verification_id: str) -> dict | None:
    return db.query_one(
        "SELECT * FROM verification_extra WHERE verification_id = ?",
        (verification_id,))


def upsert_extra(
    db: SQLiteDatabase,
    verification_id: str,
    *,
    cleanliness: str | None,
    level_status: str | None,
    inner_calib_result: str | None,
    outer_calib_result: str | None,
    abnormal_note: str | None,
    at: str,
    by: str | None,
) -> None:
    if extra_of(db, verification_id) is None:
        db.execute(
            "INSERT INTO verification_extra (verification_id, cleanliness, "
            "level_status, inner_calib_result, outer_calib_result, abnormal_note, "
            "updated_at, updated_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (verification_id, cleanliness, level_status, inner_calib_result,
             outer_calib_result, abnormal_note, at, by),
        )
    else:
        db.execute(
            "UPDATE verification_extra SET cleanliness = ?, level_status = ?, "
            "inner_calib_result = ?, outer_calib_result = ?, abnormal_note = ?, "
            "updated_at = ?, updated_by = ? WHERE verification_id = ?",
            (cleanliness, level_status, inner_calib_result, outer_calib_result,
             abnormal_note, at, by, verification_id),
        )


def find(db: SQLiteDatabase, verification_id: str) -> dict | None:
    return db.query_one(
        "SELECT v.*, b.serial_no AS balance_serial, b.model AS balance_model, "
        "b.department AS balance_department, b.range_type AS balance_range_type, "
        "ws.set_no AS weight_set_no, "
        "op.display_name AS operator_name, op.login_name AS operator_login, "
        "rv.display_name AS reviewer_name, rv.login_name AS reviewer_login "
        "FROM verification v "
        "LEFT JOIN balance b ON b.id = v.balance_id "
        "LEFT JOIN weight_set ws ON ws.id = v.weight_set_id "
        "LEFT JOIN user_account op ON op.id = v.operator_id "
        "LEFT JOIN user_account rv ON rv.id = v.reviewer_id "
        "WHERE v.id = ?",
        (verification_id,),
    )


def find_by_record_no(db: SQLiteDatabase, record_no: str) -> dict | None:
    row = db.query_one("SELECT id FROM verification WHERE record_no = ?", (record_no,))
    return find(db, row["id"]) if row else None


def last_record_no(db: SQLiteDatabase, prefix: str) -> str | None:
    """取某天已用的最大记录号（``prefix`` 形如 ``R-20260925-``）。"""
    row = db.query_one(
        "SELECT record_no FROM verification WHERE record_no LIKE ? "
        "ORDER BY record_no DESC LIMIT 1",
        (prefix + "%",),
    )
    return row["record_no"] if row else None


def exists_any(db: SQLiteDatabase) -> bool:
    return db.query_one("SELECT 1 AS present FROM verification LIMIT 1") is not None


# --------------------------------------------------------------------------- #
# 九次明细
# --------------------------------------------------------------------------- #
def insert_measurement(
    db: SQLiteDatabase,
    *,
    measurement_id: str,
    verification_id: str,
    seq: int,
    group_index: int,
    repeat_index: int,
    nominal_g: float,
    raw_display_value: str,
    raw_display_unit: str,
    decimal_places: int | None,
    normalized_g: float | None,
    lower_limit_g: float | None,
    upper_limit_g: float | None,
    judgement: str | None,
    measured_at: str | None,
    video_offset_sec: float | None,
    confidence: float | None,
) -> str:
    db.execute(
        "INSERT INTO verification_measurement (id, verification_id, seq, group_index, "
        "repeat_index, nominal_g, raw_display_value, raw_display_unit, decimal_places, "
        "normalized_g, lower_limit_g, upper_limit_g, judgement, measured_at, "
        "video_offset_sec, confidence, needs_review, is_corrected) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0)",
        (measurement_id, verification_id, seq, group_index, repeat_index, nominal_g,
         raw_display_value, raw_display_unit, decimal_places, normalized_g,
         lower_limit_g, upper_limit_g, judgement, measured_at, video_offset_sec,
         confidence),
    )
    return measurement_id


def measurements_of(db: SQLiteDatabase, verification_id: str) -> list[dict]:
    return db.query(
        "SELECT * FROM verification_measurement WHERE verification_id = ? "
        "ORDER BY seq",
        (verification_id,),
    )


# --------------------------------------------------------------------------- #
# 配置快照
# --------------------------------------------------------------------------- #
def insert_snapshot(
    db: SQLiteDatabase,
    *,
    snapshot_id: str,
    verification_id: str,
    balance_serial_no: str,
    balance_model: str | None,
    range_index: int | None,
    max_value_g: float | None,
    division_mg: float | None,
    tolerance_pct: float | None,
    rule_version: str | None,
    weight_set_no: str | None,
    captured_at: str,
) -> str:
    db.execute(
        "INSERT INTO config_snapshot (id, verification_id, balance_serial_no, "
        "balance_model, range_index, max_value_g, division_mg, tolerance_pct, "
        "rule_version, weight_set_no, captured_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (snapshot_id, verification_id, balance_serial_no, balance_model, range_index,
         max_value_g, division_mg, tolerance_pct, rule_version, weight_set_no,
         captured_at),
    )
    return snapshot_id


def insert_snapshot_weight(
    db: SQLiteDatabase,
    *,
    weight_id: str,
    snapshot_id: str,
    nominal_g: float,
    lower_limit_g: float,
    upper_limit_g: float,
    repeat_count: int,
) -> str:
    db.execute(
        "INSERT INTO config_snapshot_weight (id, snapshot_id, nominal_g, "
        "lower_limit_g, upper_limit_g, repeat_count) VALUES (?, ?, ?, ?, ?, ?)",
        (weight_id, snapshot_id, nominal_g, lower_limit_g, upper_limit_g, repeat_count),
    )
    return weight_id


def snapshot_of(db: SQLiteDatabase, verification_id: str) -> dict | None:
    return db.query_one(
        "SELECT * FROM config_snapshot WHERE verification_id = ?", (verification_id,))


def snapshot_weights_of(db: SQLiteDatabase, snapshot_id: str) -> list[dict]:
    return db.query(
        "SELECT * FROM config_snapshot_weight WHERE snapshot_id = ? "
        "ORDER BY nominal_g DESC",
        (snapshot_id,),
    )


# --------------------------------------------------------------------------- #
# 版本痕迹（只追加）
# --------------------------------------------------------------------------- #
def insert_version(
    db: SQLiteDatabase,
    *,
    version_id: str,
    verification_id: str,
    version_no: int,
    change_type: str,
    changed_at: str,
    changed_by: str | None,
    reason: str | None = None,
    before_value: str | None = None,
    after_value: str | None = None,
) -> str:
    db.execute(
        "INSERT INTO verification_version (id, verification_id, version_no, "
        "change_type, changed_at, changed_by, reason, before_value, after_value) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (version_id, verification_id, version_no, change_type, changed_at,
         changed_by, reason, before_value, after_value),
    )
    return version_id


OPERATOR_IDENTITY_UNVERIFIED = "人员未核验"


def operator_identity_review(db: SQLiteDatabase, verification_id: str) -> str | None:
    return db.scalar(
        "SELECT after_value FROM verification_version WHERE verification_id = ? "
        "AND change_type = 'edit' AND before_value = ? ORDER BY version_no DESC LIMIT 1",
        (verification_id, OPERATOR_IDENTITY_UNVERIFIED),
    )


def versions_of(db: SQLiteDatabase, verification_id: str) -> list[dict]:
    return db.query(
        "SELECT v.*, u.display_name AS changed_by_name "
        "FROM verification_version AS v "
        "LEFT JOIN user_account AS u ON u.id = v.changed_by "
        "WHERE v.verification_id = ? ORDER BY v.version_no, v.changed_at",
        (verification_id,),
    )


# --------------------------------------------------------------------------- #
# 文件索引
# --------------------------------------------------------------------------- #
def insert_file(
    db: SQLiteDatabase,
    *,
    file_id: str,
    kind: str,
    abs_path: str,
    rel_path: str | None = None,
    size_bytes: int | None = None,
    mime: str | None = None,
    verification_id: str | None = None,
    notes: str | None = None,
) -> str:
    db.execute(
        "INSERT INTO file_object (id, kind, abs_path, rel_path, size_bytes, mime, "
        "verification_id, created_at, notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (file_id, kind, abs_path, rel_path, size_bytes, mime, verification_id,
         now_iso(), notes),
    )
    return file_id


def attach_file(db: SQLiteDatabase, file_id: str, verification_id: str) -> None:
    """把已经上传的视频文件挂到记录上（任务流程先建文件、后建记录）。"""
    db.execute(
        "UPDATE file_object SET verification_id = ? WHERE id = ?",
        (verification_id, file_id),
    )


def video_of(db: SQLiteDatabase, verification_id: str) -> dict | None:
    return db.query_one(
        "SELECT * FROM file_object WHERE verification_id = ? AND kind = 'video' "
        "ORDER BY created_at DESC LIMIT 1",
        (verification_id,),
    )


# --------------------------------------------------------------------------- #
# 列表查询
# --------------------------------------------------------------------------- #
_DISPLAY_STATUS = (
    "CASE WHEN v.status = 'confirmed' AND EXISTS ("
    "SELECT 1 FROM verification_correction c "
    "WHERE c.verification_id = v.id AND c.status = 'pending'"
    ") THEN 'correction_pending' ELSE v.status END"
)


def _where(
    *,
    statuses: Sequence[str] | None,
    balance_ids: Sequence[str] | None,
    since: str | None,
    until: str | None,
    results: Sequence[str] | None,
    operator_id: str | None,
    display_status: str | None,
) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []

    if statuses:
        clauses.append(f"v.status IN ({', '.join('?' for _ in statuses)})")
        params.extend(statuses)
    if display_status:
        clauses.append(f"({_DISPLAY_STATUS}) = ?")
        params.append(display_status)
    if balance_ids:
        clauses.append(f"v.balance_id IN ({', '.join('?' for _ in balance_ids)})")
        params.extend(balance_ids)
    if results:
        clauses.append(f"v.overall_result IN ({', '.join('?' for _ in results)})")
        params.extend(results)
    if since:
        clauses.append("v.verified_on >= ?")
        params.append(since)
    if until:
        clauses.append("v.verified_on <= ?")
        params.append(until)
    if operator_id:
        clauses.append("v.operator_id = ?")
        params.append(operator_id)

    return (f"WHERE {' AND '.join(clauses)}" if clauses else ""), params


_SELECT_LIST = (
    "SELECT v.id, v.record_no, v.status, v.version_no, v.verified_on, "
    f"{_DISPLAY_STATUS} AS display_status, "
    "v.overall_result, v.release_status, v.submitted_at, v.submitted_by, v.reviewed_at, "
    "x.cleanliness, x.level_status, x.inner_calib_result, x.outer_calib_result, "
    "v.reject_reason, v.locked_at, v.remark, v.operator_id, v.reviewer_id, "
    "v.balance_id, v.created_at, v.updated_at, "
    "b.serial_no AS balance_serial, b.model AS balance_model, "
    "op.display_name AS operator_name, op.login_name AS operator_login, "
    "rv.display_name AS reviewer_name, "
    "(SELECT COUNT(*) FROM verification_measurement m "
    " WHERE m.verification_id = v.id) AS measurement_count, "
    "(SELECT COUNT(*) FROM verification_measurement m "
    " WHERE m.verification_id = v.id AND m.judgement = 'fail') AS fail_count "
    "FROM verification v "
    "LEFT JOIN verification_extra x ON x.verification_id = v.id "
    "LEFT JOIN balance b ON b.id = v.balance_id "
    "LEFT JOIN user_account op ON op.id = v.operator_id "
    "LEFT JOIN user_account rv ON rv.id = v.reviewer_id "
)


def query(
    db: SQLiteDatabase,
    *,
    statuses: Sequence[str] | None = None,
    balance_ids: Sequence[str] | None = None,
    since: str | None = None,
    until: str | None = None,
    results: Sequence[str] | None = None,
    operator_id: str | None = None,
    display_status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    clause, params = _where(statuses=statuses, balance_ids=balance_ids, since=since,
                            until=until, results=results, operator_id=operator_id,
                            display_status=display_status)
    params.extend([max(1, min(limit, 200)), max(0, offset)])
    return db.query(
        f"{_SELECT_LIST}{clause} ORDER BY v.verified_on DESC, v.record_no DESC "
        "LIMIT ? OFFSET ?",
        tuple(params),
    )


def count(
    db: SQLiteDatabase,
    *,
    statuses: Sequence[str] | None = None,
    balance_ids: Sequence[str] | None = None,
    since: str | None = None,
    until: str | None = None,
    results: Sequence[str] | None = None,
    operator_id: str | None = None,
    display_status: str | None = None,
) -> int:
    clause, params = _where(statuses=statuses, balance_ids=balance_ids, since=since,
                            until=until, results=results, operator_id=operator_id,
                            display_status=display_status)
    return int(db.scalar(
        f"SELECT COUNT(*) AS n FROM verification v {clause}", tuple(params)) or 0)


def confirmed_trend_rows(
    db: SQLiteDatabase,
    *,
    balance_id: str,
    nominal_g: float,
    since: str,
    until: str,
) -> list[dict]:
    """趋势用：已确认记录中某个砝码标称值的全部测量点。"""
    return db.query(
        "SELECT v.id AS verification_id, v.record_no, v.verified_on, "
        "v.status, v.overall_result, "
        "m.repeat_index, m.measured_at, m.normalized_g, m.judgement, "
        "w.lower_limit_g, w.upper_limit_g "
        "FROM verification v "
        "JOIN verification_measurement m ON m.verification_id = v.id "
        "LEFT JOIN config_snapshot s ON s.verification_id = v.id "
        "LEFT JOIN config_snapshot_weight w ON w.snapshot_id = s.id "
        "  AND w.nominal_g = m.nominal_g "
        "WHERE v.status = 'confirmed' AND v.balance_id = ? "
        "  AND m.nominal_g = ? AND v.verified_on >= ? AND v.verified_on <= ? "
        "ORDER BY v.verified_on, v.record_no, m.repeat_index",
        (balance_id, nominal_g, since, until),
    )


def confirmed_for_balance(db: SQLiteDatabase, *, balance_id: str,
                          until: str, limit: int = 5) -> list[dict]:
    """同一台天平在指定日期及之前最近的已确认记录。"""
    return db.query(
        "SELECT v.id, v.verified_on, v.reviewed_at "
        "FROM verification v "
        "WHERE v.status = 'confirmed' AND v.balance_id = ? "
        "AND v.verified_on IS NOT NULL AND v.verified_on <= ? "
        "ORDER BY v.verified_on DESC, v.reviewed_at DESC LIMIT ?",
        (balance_id, until, limit),
    )


def nominals_of_confirmed(db: SQLiteDatabase, balance_id: str) -> list[float]:
    rows = db.query(
        "SELECT DISTINCT m.nominal_g FROM verification v "
        "JOIN verification_measurement m ON m.verification_id = v.id "
        "WHERE v.status = 'confirmed' AND v.balance_id = ? "
        "ORDER BY m.nominal_g DESC",
        (balance_id,),
    )
    return [row["nominal_g"] for row in rows]
