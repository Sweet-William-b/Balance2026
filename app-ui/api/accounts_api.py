"""人员与权限接口（FR-PER-01）。

    GET   /api/users                 账户列表 + 角色矩阵说明
    POST  /api/users                 新增账户
    PATCH /api/users/{id}            修改姓名 / 角色
    POST  /api/users/{id}/status     启用 / 停用
    POST  /api/users/{id}/password   重置口令

★ 权限：user.view / user.create / user.edit / user.disable / user.reset_password
★ 本层只做参数校验与异常转换，业务规则全在 ``services/accounts.py``。
"""

from __future__ import annotations

from services import accounts as accounts_service
from services import security
from services.errors import ValidationError

from .request import Request


def list_users(request: Request) -> tuple[int, dict]:
    """账户列表。

    ★ 顺带回「角色与菜单权限」表的数据（``role_matrix``）。
      前端不再自己写一份说明，避免改了权限没改说明。
    """
    actor = request.actor or {}
    return 200, {
        "ok": True,
        "users": accounts_service.list_users(request.db),
        "roles": [{"value": role, "label": security.ROLE_LABELS[role]}
                  for role in security.ROLE_ORDER],
        "matrix": security.role_matrix(),
        "passwordRule": security.PASSWORD_RULE_TEXT,
        "me": {"id": actor.get("id"), "loginName": actor.get("login_name")},
    }


def create_user(request: Request) -> tuple[int, dict]:
    user = accounts_service.create_user(
        request.db,
        actor=request.actor,
        login_name=request.need_str("loginName", label="登录名"),
        display_name=request.need_str("displayName", label="姓名"),
        employee_no=request.get("employeeNo"),
        role=request.need_str("role", label="角色"),
        password=request.need_str("password", label="初始口令"),
        client_ip=request.client_ip,
    )
    return 201, {"ok": True, "user": user}


def update_user(request: Request) -> tuple[int, dict]:
    display_name = request.get("displayName")
    role = request.get("role")
    employee_no = request.get("employeeNo")
    if display_name is None and role is None and employee_no is None:
        raise ValidationError("没有要修改的字段")

    user = accounts_service.update_user(
        request.db,
        actor=request.actor,
        user_id=request.path_param("id"),
        display_name=display_name,
        role=role,
        employee_no=employee_no,
        client_ip=request.client_ip,
    )
    return 200, {"ok": True, "user": user}


def set_status(request: Request) -> tuple[int, dict]:
    active = request.get("active")
    if not isinstance(active, bool):
        raise ValidationError("字段 active 必须是 true 或 false")

    user = accounts_service.set_user_active(
        request.db,
        actor=request.actor,
        user_id=request.path_param("id"),
        active=active,
        client_ip=request.client_ip,
    )
    return 200, {"ok": True, "user": user}


def reset_password(request: Request) -> tuple[int, dict]:
    user = accounts_service.reset_user_password(
        request.db,
        actor=request.actor,
        user_id=request.path_param("id"),
        new_password=request.need_str("password", label="新口令"),
        client_ip=request.client_ip,
    )
    return 200, {
        "ok": True,
        "user": user,
        # ★ 重置自己的口令会把自己踢下线，前端据此跳回登录页
        "self": user.get("id") == (request.actor or {}).get("id"),
    }
