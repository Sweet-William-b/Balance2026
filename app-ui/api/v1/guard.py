"""v1 鉴权与权限门（路由分发和上传处理器共用）。"""

from __future__ import annotations

from services import audit, security
from services.errors import AuthError, ForbiddenError

from ..request import Request


def require(request: Request, permission: str | None = None) -> None:
    if request.actor is None:
        raise AuthError("请先登录")
    if not permission:
        return
    role = (request.actor or {}).get("role", "")
    if security.has_mobile_permission(role, permission):
        return

    audit.record(
        request.db,
        action="access_denied",
        result="denied",
        actor=request.actor,
        target_type="api",
        target_id=f"{request.method} {request.path}",
        detail=(f"缺少权限 {permission}"
                f"（角色 {security.role_label(role) or '未登录'}）"),
        client_ip=request.client_ip,
    )
    raise ForbiddenError(
        f"当前角色（{security.role_label(role) or '未登录'}）"
        "没有执行该操作的权限")
