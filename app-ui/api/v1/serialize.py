"""v1 响应形状的转换（协议 ↔ 内部字段）。"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from db import now_iso
from services import security


def user_payload(user: dict) -> dict:
    """协议里的 user：name / roles[] / permissions[]。"""
    role = user.get("role", "")
    return {
        "id": user.get("id"),
        "name": user.get("display_name") or user.get("login_name"),
        "roles": [role] if role else [],
        "permissions": security.mobile_permissions(role),
    }


def iso_now() -> str:
    return now_iso()


def decimal_string(value, places: int = 6) -> str | None:
    """把数值转成协议要求的十进制字符串；``None`` 原样返回。"""
    if value is None:
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"不是有效数值：{value!r}") from exc
    text = format(number.quantize(Decimal(1).scaleb(-places)), "f")
    # 保留固定位数：协议要求字符串稳定，前端直接显示
    return text


def trim_decimal(value, places: int = 6) -> str | None:
    """去掉多余的尾零，但至少保留一位小数。"""
    text = decimal_string(value, places)
    if text is None:
        return None
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"
