"""时间与标识的小工具。

★ 数据库无关性要求：**时间一律由应用层生成**，不在 SQL 里调用数据库的时间函数
（SQLite 是 ``datetime('now')``，PostgreSQL 是 ``NOW()``，写法与格式都不同）。
★ 主键一律用 UUID：``AUTOINCREMENT`` 与 ``SERIAL`` 不通用。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

#: 系统统一时区。SRS 3.3：服务器应使用实验室受控时间源。
#: 固定 +08:00 而不依赖操作系统的时区设置，避免不同机器结果不一致。
LOCAL_TZ = timezone(timedelta(hours=8), "Asia/Shanghai")


def new_id() -> str:
    """生成 36 位 UUID 字符串。所有表的主键都用它。"""
    return str(uuid.uuid4())


def now() -> datetime:
    """当前时刻（带 +08:00 时区）。"""
    return datetime.now(LOCAL_TZ)


def to_iso(moment: datetime | None = None) -> str:
    """转成库里的时间字符串格式，形如 ``2026-10-12T17:40:13.123+08:00``。

    ★ ISO 8601 的字典序与时间序一致，所以范围查询可以直接用字符串比较，
      不需要任何数据库的日期函数 —— 这是数据库无关性的关键。
    ★ 精确到**毫秒**而不是秒：审计日志一秒内可能产生多条，
      只到秒的话 `ORDER BY occurred_at` 在秒内是随机的
      （id 是 UUID，不能当次序用）。毫秒仍可被 datetime.fromisoformat 解析。
    """
    moment = moment or now()
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=LOCAL_TZ)
    return moment.astimezone(LOCAL_TZ).isoformat(timespec="milliseconds")


def now_iso() -> str:
    """当前时刻的 ISO 字符串。"""
    return to_iso()


def parse_iso(text: str) -> datetime:
    """把库里的时间字符串解析回 ``datetime``。"""
    return datetime.fromisoformat(text)


def date_only(moment: datetime | None = None) -> str:
    """只要日期部分的 ``YYYY-MM-DD``（给 ``verified_on`` 这类字段用）。"""
    return (moment or now()).astimezone(LOCAL_TZ).strftime("%Y-%m-%d")


def to_bool_int(value: object) -> int:
    """把 Python 真假值转成库里用的 0/1（SQLite 没有 BOOLEAN 类型）。"""
    return 1 if value else 0
