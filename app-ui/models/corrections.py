"""受控更正申请的数据访问。

记录确认后不能直接改；检测人员提交申请，复核人员批准/拒绝。
``proposed_changes`` 是 JSON 文本，服务层负责解析与校验。
"""

from __future__ import annotations

from db import SQLiteDatabase

_SELECT = (
    "SELECT c.*, v.record_no, v.status AS record_status, "
    "v.operator_id, v.overall_result, v.verified_on, "
    "u.display_name AS requester_name, u.login_name AS requester_login, "
    "d.display_name AS decider_name "
    "FROM verification_correction c "
    "JOIN verification v ON v.id = c.verification_id "
    "LEFT JOIN user_account u ON u.id = c.requested_by "
    "LEFT JOIN user_account d ON d.id = c.decided_by "
)


def insert(
    db: SQLiteDatabase,
    *,
    correction_id: str,
    verification_id: str,
    requested_by: str,
    requested_at: str,
    reason: str,
    proposed_changes: str,
) -> str:
    db.execute(
        "INSERT INTO verification_correction (id, verification_id, requested_by, "
        "requested_at, reason, proposed_changes, status) "
        "VALUES (?, ?, ?, ?, ?, ?, 'pending')",
        (correction_id, verification_id, requested_by, requested_at, reason,
         proposed_changes),
    )
    return correction_id


def find(db: SQLiteDatabase, correction_id: str) -> dict | None:
    return db.query_one(f"{_SELECT}WHERE c.id = ?", (correction_id,))


def pending_for_record(db: SQLiteDatabase, verification_id: str) -> dict | None:
    return db.query_one(
        f"{_SELECT}WHERE c.verification_id = ? AND c.status = 'pending' "
        "ORDER BY c.requested_at DESC LIMIT 1",
        (verification_id,),
    )


def list_corrections(
    db: SQLiteDatabase,
    *,
    status: str | None = None,
    requested_by: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    clauses: list[str] = []
    params: list = []
    if status:
        clauses.append("c.status = ?")
        params.append(status)
    if requested_by:
        clauses.append("c.requested_by = ?")
        params.append(requested_by)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.extend([max(1, min(limit, 100)), max(0, offset)])
    return db.query(
        f"{_SELECT}{where} ORDER BY c.requested_at DESC LIMIT ? OFFSET ?",
        tuple(params),
    )


def count(
    db: SQLiteDatabase,
    *,
    status: str | None = None,
    requested_by: str | None = None,
) -> int:
    clauses: list[str] = []
    params: list = []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if requested_by:
        clauses.append("requested_by = ?")
        params.append(requested_by)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return int(db.scalar(
        f"SELECT COUNT(*) AS n FROM verification_correction {where}",
        tuple(params)) or 0)


def mark_decided(
    db: SQLiteDatabase,
    correction_id: str,
    *,
    status: str,
    decided_by: str,
    decided_at: str,
    decision_note: str | None,
) -> None:
    db.execute(
        "UPDATE verification_correction SET status = ?, decided_by = ?, "
        "decided_at = ?, decision_note = ? WHERE id = ?",
        (status, decided_by, decided_at, decision_note, correction_id),
    )
