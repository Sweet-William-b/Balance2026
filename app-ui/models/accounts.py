"""用户账户与会话的数据访问。

★ 这里只写 SQL，不做业务判断。
   "能不能停用"、"密码对不对" 这类规则在 services/ 里。

★ 账户**只停用不删除**（FR-PER-01：停用后历史记录中的人员信息仍可追溯）。
   所以这个模块里**没有** delete 函数，一个都没有。
"""

from __future__ import annotations

from typing import Any, Sequence

from db import SQLiteDatabase, new_id, now_iso

#: 允许的角色（与 schema.sql 的 CHECK 一致）
ROLES = ("admin", "operator", "reviewer")

#: 允许的状态
STATUSES = ("active", "disabled")

_USER_COLUMNS = (
    "id, login_name, display_name, role, status, must_change_pwd, "
    "created_at, created_by, updated_at, updated_by, "
    "disabled_at, disabled_by, last_login_at, failed_login_cnt, employee_code, department"
)


# --------------------------------------------------------------------------- #
# 账户
# --------------------------------------------------------------------------- #
def count_users(db: SQLiteDatabase) -> int:
    """账户总数。用于判断"是否还需要初始化"。"""
    return int(db.scalar("SELECT COUNT(*) AS n FROM user_account") or 0)


def count_active_admins(db: SQLiteDatabase) -> int:
    """在用的管理员数量。

    用于挡住"把最后一个管理员停用/降级"这种会把系统锁死的操作。
    """
    return int(db.scalar(
        "SELECT COUNT(*) AS n FROM user_account "
        "WHERE role = 'admin' AND status = 'active'") or 0)


def find_by_login(db: SQLiteDatabase, login_name: str) -> dict | None:
    """按登录名取账户，**包含密码字段**（仅登录校验时使用）。"""
    return db.query_one(
        "SELECT * FROM user_account WHERE login_name = ?", (login_name,))


def find_by_id(db: SQLiteDatabase, user_id: str) -> dict | None:
    """按 id 取账户，**不含密码字段**（避免密码哈希到处流转）。"""
    return db.query_one(
        f"SELECT {_USER_COLUMNS} FROM user_account WHERE id = ?", (user_id,))


def list_users(db: SQLiteDatabase) -> list[dict]:
    """全部账户，管理员在前、然后按登录名。"""
    return db.query(
        f"SELECT {_USER_COLUMNS} FROM user_account "
        "ORDER BY CASE role WHEN 'admin' THEN 0 WHEN 'reviewer' THEN 1 ELSE 2 END, "
        "login_name")


def insert_user(
    db: SQLiteDatabase,
    *,
    login_name: str,
    display_name: str,
    role: str,
    password_hash: str,
    password_salt: str,
    password_algo: str,
    password_iter: int,
    created_by: str | None,
    must_change_pwd: bool = False,
) -> str:
    """新增账户，返回新 id。"""
    user_id = new_id()
    db.execute(
        "INSERT INTO user_account (id, login_name, display_name, role, status, "
        "password_hash, password_salt, password_algo, password_iter, must_change_pwd, "
        "created_at, created_by) "
        "VALUES (?, ?, ?, ?, 'active', ?, ?, ?, ?, ?, ?, ?)",
        (user_id, login_name, display_name, role, password_hash, password_salt,
         password_algo, password_iter, 1 if must_change_pwd else 0,
         now_iso(), created_by),
    )
    return user_id


def update_profile(
    db: SQLiteDatabase,
    user_id: str,
    *,
    display_name: str | None = None,
    role: str | None = None,
    updated_by: str | None = None,
) -> None:
    """改姓名或角色。只更新传进来的字段。"""
    sets: list[str] = []
    params: list[Any] = []
    if display_name is not None:
        sets.append("display_name = ?")
        params.append(display_name)
    if role is not None:
        sets.append("role = ?")
        params.append(role)
    if not sets:
        return
    sets.append("updated_at = ?")
    params.append(now_iso())
    sets.append("updated_by = ?")
    params.append(updated_by)
    params.append(user_id)
    db.execute(f"UPDATE user_account SET {', '.join(sets)} WHERE id = ?", tuple(params))


def set_status(
    db: SQLiteDatabase,
    user_id: str,
    *,
    active: bool,
    changed_by: str | None = None,
) -> None:
    """启用 / 停用。**没有删除**。"""
    if active:
        db.execute(
            "UPDATE user_account SET status = 'active', disabled_at = NULL, "
            "disabled_by = NULL, updated_at = ?, updated_by = ? WHERE id = ?",
            (now_iso(), changed_by, user_id))
    else:
        db.execute(
            "UPDATE user_account SET status = 'disabled', disabled_at = ?, "
            "disabled_by = ?, updated_at = ?, updated_by = ? WHERE id = ?",
            (now_iso(), changed_by, now_iso(), changed_by, user_id))


def set_password(
    db: SQLiteDatabase,
    user_id: str,
    *,
    password_hash: str,
    password_salt: str,
    password_algo: str,
    password_iter: int,
    must_change_pwd: bool = False,
    updated_by: str | None = None,
) -> None:
    db.execute(
        "UPDATE user_account SET password_hash = ?, password_salt = ?, "
        "password_algo = ?, password_iter = ?, must_change_pwd = ?, "
        "updated_at = ?, updated_by = ? WHERE id = ?",
        (password_hash, password_salt, password_algo, password_iter,
         1 if must_change_pwd else 0, now_iso(), updated_by, user_id))


def note_login(db: SQLiteDatabase, user_id: str, *, success: bool) -> None:
    """记录一次登录尝试。失败次数用于将来的锁定策略。"""
    if success:
        db.execute(
            "UPDATE user_account SET last_login_at = ?, failed_login_cnt = 0 WHERE id = ?",
            (now_iso(), user_id))
    else:
        db.execute(
            "UPDATE user_account SET failed_login_cnt = failed_login_cnt + 1 WHERE id = ?",
            (user_id,))


# --------------------------------------------------------------------------- #
# 会话
# --------------------------------------------------------------------------- #
def insert_session(
    db: SQLiteDatabase,
    *,
    token: str,
    user_id: str,
    issued_at: str,
    expires_at: str,
    client_ip: str | None = None,
    user_agent: str | None = None,
) -> None:
    db.execute(
        "INSERT INTO session (token, user_id, issued_at, expires_at, client_ip, user_agent) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (token, user_id, issued_at, expires_at, client_ip, user_agent))


def find_session(db: SQLiteDatabase, token: str) -> dict | None:
    """取会话。**不判断是否过期**——那是业务层的事。"""
    return db.query_one("SELECT * FROM session WHERE token = ?", (token,))


def touch_session(db: SQLiteDatabase, token: str) -> None:
    db.execute("UPDATE session SET last_seen_at = ? WHERE token = ?", (now_iso(), token))


def revoke_session(db: SQLiteDatabase, token: str) -> None:
    db.execute("UPDATE session SET revoked_at = ? WHERE token = ?", (now_iso(), token))


def revoke_sessions_of_user(db: SQLiteDatabase, user_id: str, *, except_token: str | None = None) -> int:
    """踢掉某人的所有会话。

    停用账户时必须调用——否则他手上的旧会话还能继续用。
    """
    return db.execute(
        "UPDATE session SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL "
        "AND (? IS NULL OR token <> ?)",
        (now_iso(), user_id, except_token, except_token))


def purge_expired_sessions(db: SQLiteDatabase, before_iso: str) -> int:
    """清掉已过期的会话记录。"""
    return db.execute("DELETE FROM session WHERE expires_at < ?", (before_iso,))


def list_sessions(db: SQLiteDatabase, user_id: str) -> list[dict]:
    return db.query(
        "SELECT token, issued_at, expires_at, last_seen_at, client_ip, revoked_at "
        "FROM session WHERE user_id = ? ORDER BY issued_at DESC", (user_id,))


def set_details(db, user_id, employee_code, department):
    db.execute("UPDATE user_account SET employee_code=?,department=? WHERE id=?",
               (employee_code, department, user_id))


def count_admins(db):
    return int(db.scalar("SELECT COUNT(*) FROM user_account WHERE role='admin'") or 0)
