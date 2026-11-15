"""认证相关接口。

    GET  /api/session        当前登录状态 + 角色 + **完整左侧目录**（带 enabled 标记）
    POST /api/login          登录
    POST /api/logout         退出
    GET  /api/setup/status   是否需要初始化（**仅本机**）
    POST /api/setup          创建第一个管理员（**仅本机**）

★ 初始化接口只允许本机访问。
  因为服务监听内网时，"谁先打开页面谁就能建管理员"是个真实风险。
"""

from __future__ import annotations

from services import accounts as accounts_service, auth, security
from services.errors import AuthError, ForbiddenError
from models import accounts as accounts_model

from .request import Request


def _require_local(request: Request) -> None:
    if not request.is_local:
        raise ForbiddenError(
            "初始化只能在服务器本机（127.0.0.1）上进行，"
            "请到服务器上打开 http://127.0.0.1 完成初始化")


def session(request: Request) -> tuple[int, dict]:
    """当前会话。

    未登录也返回 200，只是 ``authenticated: false`` ——
    前端要拿 ``setupRequired`` 来决定是显示初始化向导还是登录页。
    """
    db = request.db
    needs_setup = auth.setup_required(db)

    if request.actor is None:
        return 200, {
            "authenticated": False,
            "setupRequired": needs_setup,
            "setupAllowedFromHere": request.is_local,
        }

    user = auth.public_user(request.actor) or {}
    using_default = accounts_service.is_using_default_password(request.db, user)
    return 200, {
        "authenticated": True,
        "setupRequired": False,
        "user": user,
        "role": user.get("role"),
        "roleLabel": security.role_label(user.get("role", "")),
        "landing": security.landing_route(user.get("role", "")),
        # ★ 还在用公开的初始口令 → 前端持续提示。
        #   选择了"不强制修改"，那就得让这个风险一直可见。
        "usingDefaultPassword": using_default,
        # ★ 完整的左侧目录：所有角色看到的条目完全相同，
        #   无权限的带 enabled=false —— 前端据此置灰，而不是隐藏。
        "menu": security.build_menu(user.get("role", "")),
        "permissions": sorted(security.permissions_for(user.get("role", ""))),
    }


def login(request: Request) -> tuple[int, dict]:
    """登录。成功时由服务端下发会话 Cookie（在 server.py 里设置）。"""
    login_name = request.need_str("loginName", label="登录名")
    password = request.need_str("password", label="密码")

    result = auth.login(
        request.db,
        login_name=login_name,
        password=password,
        client_ip=request.client_ip,
        user_agent=request.user_agent,
    )
    user = result["user"] or {}
    return 200, {
        "ok": True,
        "token": result["token"],
        "expiresAt": result["expiresAt"],
        "user": user,
        "landing": security.landing_route(user.get("role", "")),
        "menu": security.build_menu(user.get("role", "")),
    }


def logout(request: Request) -> tuple[int, dict]:
    if request.token:
        auth.logout(request.db, token=request.token, client_ip=request.client_ip)
    return 200, {"ok": True}


def setup_status(request: Request) -> tuple[int, dict]:
    """是否还需要初始化。**不做任何改动。**

    顺带把口令规则告诉前端 —— 规则只有服务端一份，前端照着显示即可，
    免得两边各写一套、改了不同步。
    """
    return 200, {
        "required": auth.setup_required(request.db),
        "allowedFromHere": request.is_local,
        "passwordRule": security.PASSWORD_RULE_TEXT,
        # 仅本机、且仍是初始口令时，给测试登录用的快捷账号。
        # 改过密码的账号会自动消失；内网其他机器看不到。
        "quickAccounts": _quick_accounts(request),
    }


def _quick_accounts(request: Request) -> list[dict]:
    items: list[dict] = []
    for login_name, _display, _role in security.SEED_ACCOUNTS:
        user = accounts_model.find_by_login(request.db, login_name)
        if (user is None or user.get("status") != "active"
                or not accounts_service.is_using_default_password(request.db, user)):
            continue
        items.append({
            "loginName": login_name,
            "displayName": user.get("display_name") or login_name,
            "role": user["role"],
            "roleLabel": security.ROLE_LABELS.get(user["role"], user["role"]),
            "password": security.DEFAULT_PASSWORD,
        })
    return items


def setup(request: Request) -> tuple[int, dict]:
    """创建第一个系统管理员。"""
    _require_local(request)

    user = auth.create_first_admin(
        request.db,
        login_name=request.need_str("loginName", label="登录名"),
        display_name=request.need_str("displayName", label="姓名"),
        password=request.need_str("password", label="密码"),
        client_ip=request.client_ip,
    )
    return 201, {"ok": True, "user": user}


def change_password(request: Request) -> tuple[int, dict]:
    """本人修改密码。需要已登录。"""
    if request.actor is None:
        raise AuthError("请先登录")

    auth.change_own_password(
        request.db,
        user=request.actor,
        current_password=request.need_str("currentPassword", label="当前密码"),
        new_password=request.need_str("newPassword", label="新密码"),
        client_ip=request.client_ip,
    )
    return 200, {"ok": True}
