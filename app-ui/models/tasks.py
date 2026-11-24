"""识别任务的数据访问（手机上传 / 网页本地文件共用）。"""

from __future__ import annotations

from typing import Any, Sequence

from db import SQLiteDatabase, now_iso

STATUSES = ("queued", "processing", "completed", "failed")
STAGES = ("queued", "preprocessing", "recognizing", "evaluating",
          "saving", "completed", "failed")
CANCEL_REQUESTED = "TASK_CANCEL_REQUESTED"
CANCELLED = "TASK_CANCELLED"

_SELECT = (
    "SELECT t.*, b.serial_no AS balance_serial, b.model AS balance_model, "
    "w.set_no AS weight_set_no, f.abs_path AS video_path, "
    "f.size_bytes AS video_size_bytes, u.display_name AS user_name "
    "FROM recognition_task t "
    "LEFT JOIN balance b ON b.id = t.balance_id "
    "LEFT JOIN weight_set w ON w.id = t.weight_set_id "
    "LEFT JOIN file_object f ON f.id = t.video_file_id "
    "LEFT JOIN user_account u ON u.id = t.user_id "
)


def insert(
    db: SQLiteDatabase,
    *,
    task_id: str,
    client_request_id: str,
    user_id: str,
    source: str,
    balance_id: str,
    weight_set_id: str,
    department: str,
    video_file_id: str | None,
    video_start_time: str,
    created_at: str,
    expected_employee_no: str | None = None,
    collection_context: str | None = None,
) -> str:
    db.execute(
        "INSERT INTO recognition_task (id, client_request_id, user_id, source, "
        "balance_id, weight_set_id, department, video_file_id, video_start_time, "
        "expected_employee_no, collection_context, status, stage, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', 'queued', ?, ?)",
        (task_id, client_request_id, user_id, source, balance_id, weight_set_id,
         department, video_file_id, video_start_time, expected_employee_no, collection_context,
         created_at, created_at),
    )
    return task_id


def find(db: SQLiteDatabase, task_id: str) -> dict | None:
    return db.query_one(f"{_SELECT}WHERE t.id = ?", (task_id,))


def video_file_of(db: SQLiteDatabase, task_id: str) -> dict | None:
    return db.query_one("SELECT f.* FROM recognition_task t JOIN file_object f ON f.id=t.video_file_id WHERE t.id=?",
                        (task_id,))


def find_by_client(db: SQLiteDatabase, user_id: str,
                   client_request_id: str) -> dict | None:
    return db.query_one(
        f"{_SELECT}WHERE t.user_id = ? AND t.client_request_id = ?",
        (user_id, client_request_id))


def by_record(db: SQLiteDatabase, record_id: str) -> dict | None:
    return db.query_one(
        f"{_SELECT}WHERE t.record_id = ? ORDER BY t.created_at DESC LIMIT 1",
        (record_id,))


def claim_next(db: SQLiteDatabase) -> dict | None:
    """取最早的一个 queued 任务并原子地改成 processing。"""
    with db.transaction():
        row = db.query_one(
            "SELECT id FROM recognition_task WHERE status = 'queued' "
            "ORDER BY created_at LIMIT 1")
        if row is None:
            return None
        at = now_iso()
        changed = db.execute(
            "UPDATE recognition_task SET status = 'processing', "
            "stage = 'preprocessing', started_at = ?, updated_at = ? "
            "WHERE id = ? AND status = 'queued'",
            (at, at, row["id"]))
        if changed != 1:
            return None
    return find(db, row["id"])


def update_progress(
    db: SQLiteDatabase,
    task_id: str,
    *,
    stage: str,
    progress_percent: float | None,
    message: str | None = None,
) -> None:
    db.execute(
        "UPDATE recognition_task SET stage = ?, progress_percent = ?, "
        "message = ?, updated_at = ? WHERE id = ? AND status = 'processing' "
        "AND COALESCE(error_code, '') <> 'TASK_CANCEL_REQUESTED'",
        (stage, progress_percent, message, now_iso(), task_id))


def mark_completed(db: SQLiteDatabase, task_id: str, *, record_id: str) -> None:
    at = now_iso()
    db.execute(
        "UPDATE recognition_task SET status = 'completed', stage = 'completed', "
        "progress_percent = 100, message = '处理完成', record_id = ?, "
        "finished_at = ?, updated_at = ? WHERE id = ? "
        "AND COALESCE(error_code, '') NOT IN ('TASK_CANCEL_REQUESTED','TASK_CANCELLED')",
        (record_id, at, at, task_id))


def mark_awaiting_time(db: SQLiteDatabase, task_id: str) -> None:
    """识别已完成，但还不知道视频拍摄时间，暂不生成记录。"""
    at = now_iso()
    db.execute(
        "UPDATE recognition_task SET status = 'completed', stage = 'completed', "
        "progress_percent = 100, message = '请填写视频拍摄开始时间', "
        "record_id = NULL, finished_at = ?, updated_at = ? WHERE id = ? "
        "AND COALESCE(error_code, '') NOT IN ('TASK_CANCEL_REQUESTED','TASK_CANCELLED')",
        (at, at, task_id))


def complete_with_time(db: SQLiteDatabase, task_id: str, *,
                       video_start_time: str, record_id: str) -> None:
    at = now_iso()
    db.execute(
        "UPDATE recognition_task SET status = 'completed', stage = 'completed', "
        "progress_percent = 100, message = '处理完成', video_start_time = ?, "
        "record_id = ?, finished_at = COALESCE(finished_at, ?), updated_at = ? WHERE id = ?",
        (video_start_time, record_id, at, at, task_id))


def update_identity(db: SQLiteDatabase, task_id: str, *, balance_id: str,
                    weight_set_id: str, operator_identity_status: str | None = None,
                    ) -> None:
    """网页任务识别完成后，把任务上的台账改成实际识别到的天平/套装。"""
    db.execute(
        "UPDATE recognition_task SET balance_id = ?, weight_set_id = ?, "
        "operator_identity_status = ?, updated_at = ? WHERE id = ?",
        (balance_id, weight_set_id, operator_identity_status, now_iso(), task_id))


def mark_failed(db: SQLiteDatabase, task_id: str, *,
                code: str, message: str) -> None:
    at = now_iso()
    db.execute(
        "UPDATE recognition_task SET status = 'failed', stage = 'failed', "
        "error_code = ?, error_message = ?, message = ?, finished_at = ?, "
        "updated_at = ? WHERE id = ? "
        "AND COALESCE(error_code, '') NOT IN ('TASK_CANCEL_REQUESTED','TASK_CANCELLED')",
        (code, message, message, at, at, task_id))


def request_cancel(db: SQLiteDatabase, task_id: str) -> None:
    db.execute("UPDATE recognition_task SET error_code=?, message='正在中止识别', updated_at=? "
               "WHERE id=? AND status='processing' AND record_id IS NULL",
               (CANCEL_REQUESTED, now_iso(), task_id))


def mark_cancelled(db: SQLiteDatabase, task_id: str) -> None:
    at = now_iso()
    db.execute("UPDATE recognition_task SET status='failed', stage='failed', error_code=?, "
               "error_message='任务已由校验人员中止', message='已中止', finished_at=?, updated_at=? "
               "WHERE id=? AND status IN ('queued','processing') AND record_id IS NULL",
               (CANCELLED, at, at, task_id))


def recover_processing(db: SQLiteDatabase) -> int:
    """服务重启：把上次中断的 processing 任务标记为失败（不自动重试）。"""
    at = now_iso()
    return db.execute(
        "UPDATE recognition_task SET status = 'failed', stage = 'failed', "
        "error_code = 'SERVICE_RESTARTED', "
        "error_message = '服务在任务完成前重启，请重新上传', "
        "message = '服务在任务完成前重启', finished_at = ?, updated_at = ? "
        "WHERE status = 'processing'",
        (at, at))


def query(
    db: SQLiteDatabase,
    *,
    user_id: str | None = None,
    status: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> list[dict]:
    clauses: list[str] = []
    params: list[Any] = []
    if user_id:
        clauses.append("t.user_id = ?")
        params.append(user_id)
    if status:
        clauses.append("t.status = ?")
        params.append(status)
    clause = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.extend([max(1, min(limit, 100)), max(0, offset)])
    return db.query(
        f"{_SELECT}{clause} ORDER BY t.created_at DESC LIMIT ? OFFSET ?",
        tuple(params))


def count(
    db: SQLiteDatabase,
    *,
    user_id: str | None = None,
    status: str | None = None,
) -> int:
    clauses: list[str] = []
    params: list[Any] = []
    if user_id:
        clauses.append("user_id = ?")
        params.append(user_id)
    if status:
        clauses.append("status = ?")
        params.append(status)
    clause = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return int(db.scalar(
        f"SELECT COUNT(*) AS n FROM recognition_task {clause}", tuple(params)) or 0)


def statuses() -> Sequence[str]:
    return STATUSES
