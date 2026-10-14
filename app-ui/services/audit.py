"""审计写入的统一入口。

★ 业务代码只调这里，**不直接碰 models.audit**。
  这样"哪些行为要留痕、怎么描述前后值"就只有这一个地方说了算。

FR-AUD-01 要求记录八类行为：
    登录、导入、修正、提交、复核、配置变更、导出、受控更正
"""

from __future__ import annotations

import json
from typing import Any

from db import SQLiteDatabase
from models import audit as audit_model


def _as_text(value: Any) -> str | None:
    """把前后值转成字符串存库。

    字典/列表转成 JSON；其余交给 ``str()``。这样查日志时能直接看，不需要再解析。
    """
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, (dict, list, tuple)):
        try:
            return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
        except (TypeError, ValueError):
            return str(value)
    return str(value)


def record(
    db: SQLiteDatabase,
    *,
    action: str,
    result: str = "success",
    actor: dict | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    before: Any = None,
    after: Any = None,
    detail: str | None = None,
    client_ip: str | None = None,
) -> str:
    """写一条审计记录。

    ``actor`` 是 user_account 的一行（取自当前会话）。为 ``None`` 时表示匿名操作
    —— 例如登录失败时还不知道是谁，此时 ``actor_login`` 留给调用方写进 ``detail``。

    ★ 无论成功还是失败都会留痕：``result`` 取 ``success`` / ``denied`` / ``failed``。
      越权被拒（``denied``）也必须记 —— 这是 AT-01 的验收点之一。
    """
    return audit_model.append(
        db,
        action=action,
        result=result,
        actor_id=(actor or {}).get("id"),
        actor_login=(actor or {}).get("login_name"),
        actor_role=(actor or {}).get("role"),
        target_type=target_type,
        target_id=target_id,
        before_value=_as_text(before),
        after_value=_as_text(after),
        detail=detail,
        client_ip=client_ip,
    )
