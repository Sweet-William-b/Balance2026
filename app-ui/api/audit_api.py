"""审计日志查询接口（FR-AUD-01）。

    GET /api/audit?action=&result=&actor=&targetType=&since=&until=&limit=&offset=

★ 只读。审计日志在应用层**没有**改删入口，数据库层还有触发器兜底。
★ 日期筛选接受两种形式：
    - ``2026-10-12``（只给日期，按整天展开）
    - 完整 ISO 8601 时间
"""

from __future__ import annotations

from datetime import datetime

from db import to_iso
from models import audit as audit_model
from services.errors import ValidationError

from .request import Request


def _iso_day(value: str | None, *, end: bool) -> str | None:
    """把 ``YYYY-MM-DD`` 展开成当天起止的 ISO 时间；其它形式原样返回。"""
    if not value:
        return None
    value = value.strip()
    if len(value) != 10:
        return value
    try:
        day = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValidationError(f"日期格式不正确：{value}") from exc
    clock = "T23:59:59.999" if end else "T00:00:00.000"
    return to_iso(datetime.fromisoformat(value + clock))


def query(request: Request) -> tuple[int, dict]:
    limit = max(1, min(request.q_int("limit", 50) or 50, 200))
    offset = max(0, request.q_int("offset", 0) or 0)

    filters = {
        "actor_login": (request.q("actor") or "").strip() or None,
        "action": (request.q("action") or "").strip() or None,
        "result": (request.q("result") or "").strip() or None,
        "target_type": (request.q("targetType") or "").strip() or None,
        "since": _iso_day(request.q("since"), end=False),
        "until": _iso_day(request.q("until"), end=True),
    }

    rows = audit_model.query(
        request.db, limit=limit, offset=offset, **filters)
    total = audit_model.count(request.db, **filters)

    return 200, {
        "ok": True,
        "rows": rows,
        "total": total,
        "limit": limit,
        "offset": offset,
        # 字典由服务端给，前端不再硬编码一份（action 的 CHECK 约束在 schema 里）
        "actions": list(audit_model.ACTIONS),
        "results": list(audit_model.RESULTS),
    }
