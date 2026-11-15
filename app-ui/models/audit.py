"""审计日志的数据访问。

★★ 本模块**只有追加和查询，没有任何修改或删除函数**。★★
    这是审计不可篡改的**第一道防线**（第二道是 triggers.sqlite.sql 里的触发器）。
    业务代码即使想改日志，也没有可调用的接口。

FR-AUD-01：日志至少包含 **操作者、时间、对象、动作和结果**。
"""

from __future__ import annotations

from typing import Any, Sequence

from db import SQLiteDatabase, new_id, now_iso

#: 允许的动作（与 schema.sql 的 CHECK 一致）
ACTIONS = (
    "login",                  # 登录
    "import",                 # 导入视频
    "correct",                # 识别修正
    "submit",                 # 提交复核
    "review",                 # 复核（确认 / 退回）
    "config_change",          # 配置变更（账户 / 天平 / 砝码套装）
    "export",                 # 导出 PDF
    "controlled_correction",  # 受控更正
    "access_denied",          # 越权被拒（FR-AUTH-02 要求「越权操作被拒绝并记录」）
)

RESULTS = ("success", "denied", "failed")


def append(
    db: SQLiteDatabase,
    *,
    action: str,
    result: str = "success",
    actor_id: str | None = None,
    actor_login: str | None = None,
    actor_role: str | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    before_value: Any = None,
    after_value: Any = None,
    detail: str | None = None,
    client_ip: str | None = None,
) -> str:
    """追加一条审计记录，返回其 id。

    ``actor_login`` / ``actor_role`` 是**冗余保存**的：
    即使账户后来改名或换了角色，历史日志仍然显示"当时是谁、以什么身份"做的。

    ``before_value`` / ``after_value`` 接受任意可 JSON 序列化的对象，
    由调用方（services/audit.py）负责转成字符串。
    """
    entry_id = new_id()
    db.execute(
        "INSERT INTO audit_log (id, occurred_at, actor_id, actor_login, actor_role, "
        "action, target_type, target_id, before_value, after_value, result, detail, "
        "client_ip) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (entry_id, now_iso(), actor_id, actor_login, actor_role, action,
         target_type, target_id, before_value, after_value, result, detail, client_ip),
    )
    return entry_id


def query(
    db: SQLiteDatabase,
    *,
    limit: int = 100,
    offset: int = 0,
    actor_id: str | None = None,
    actor_login: str | None = None,
    action: str | None = None,
    result: str | None = None,
    target_type: str | None = None,
    since: str | None = None,
    until: str | None = None,
) -> list[dict]:
    """按条件查审计日志，最新的在前。

    ★ 时间比较直接用字符串 —— ISO 8601 的字典序与时间序一致，
      因此不需要任何数据库的日期函数（数据库无关性）。
    """
    where: list[str] = []
    params: list[Any] = []

    if actor_id:
        where.append("actor_id = ?")
        params.append(actor_id)
    if actor_login:
        where.append("actor_login LIKE ?")
        params.append(f"%{actor_login}%")
    if action:
        where.append("action = ?")
        params.append(action)
    if result:
        where.append("result = ?")
        params.append(result)
    if target_type:
        where.append("target_type = ?")
        params.append(target_type)
    if since:
        where.append("occurred_at >= ?")
        params.append(since)
    if until:
        where.append("occurred_at <= ?")
        params.append(until)

    clause = f"WHERE {' AND '.join(where)}" if where else ""
    params.extend([max(1, min(limit, 1000)), max(0, offset)])

    return db.query(
        "SELECT id, occurred_at, actor_id, actor_login, actor_role, action, "
        "target_type, target_id, before_value, after_value, result, detail, client_ip "
        f"FROM audit_log {clause} ORDER BY occurred_at DESC, id DESC LIMIT ? OFFSET ?",
        tuple(params))


def count(
    db: SQLiteDatabase,
    *,
    actor_id: str | None = None,
    actor_login: str | None = None,
    action: str | None = None,
    result: str | None = None,
    target_type: str | None = None,
    since: str | None = None,
    until: str | None = None,
) -> int:
    """满足条件的记录总数（分页用）。筛选条件必须与 :func:`query` 完全一致。"""
    where: list[str] = []
    params: list[Any] = []
    if actor_id:
        where.append("actor_id = ?")
        params.append(actor_id)
    if actor_login:
        where.append("actor_login LIKE ?")
        params.append(f"%{actor_login}%")
    if action:
        where.append("action = ?")
        params.append(action)
    if result:
        where.append("result = ?")
        params.append(result)
    if target_type:
        where.append("target_type = ?")
        params.append(target_type)
    if since:
        where.append("occurred_at >= ?")
        params.append(since)
    if until:
        where.append("occurred_at <= ?")
        params.append(until)
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    return int(db.scalar(f"SELECT COUNT(*) AS n FROM audit_log {clause}", tuple(params)) or 0)
