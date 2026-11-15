"""v1 登录、当前人员、退出、健康检查。"""

from __future__ import annotations

from db import now_iso
from services import auth
from services.errors import ValidationError

from . import serialize
from ..request import Request


def health(request: Request) -> tuple[int, dict]:
    """不要求登录的连通性测试。"""
    return 200, {
        "status": "ok",
        "service": "balance-backend",
        "api_version": "v1",
        "time": now_iso(),
    }


def login(request: Request) -> tuple[int, dict]:
    username = (request.get("username") or request.get("loginName") or "").strip()
    password = request.get("password") or ""
    if not username:
        raise ValidationError("缺少必填字段：username")
    if not password:
        raise ValidationError("缺少必填字段：password")

    result = auth.login(
        request.db,
        login_name=username,
        password=password,
        client_ip=request.client_ip,
        user_agent=request.user_agent,
    )
    return 200, {
        "access_token": result["token"],
        "token_type": "Bearer",
        "expires_at": result["expiresAt"],
        "user": serialize.user_payload(result["user"] or {}),
    }


def me(request: Request) -> tuple[int, dict]:
    return 200, serialize.user_payload(request.actor or {})


def logout(request: Request) -> tuple[int, dict]:
    if request.token:
        auth.logout(request.db, token=request.token, client_ip=request.client_ip)
    return 200, {"ok": True}
