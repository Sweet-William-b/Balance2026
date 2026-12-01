"""路由表与权限门。

★ 这是**唯一**决定"谁能调哪个接口"的地方。
  server.py 只负责把原始请求打包成 Request、调用 :func:`dispatch`、发响应。

三道关，顺序固定：

    ① 解析会话    —— 无论公开与否都解析，公开接口也要知道是谁在调
    ② 登录检查    —— 非公开接口要求 ``actor`` 不为空
    ③ 权限检查    —— 按「角色 × 操作」矩阵判定；**拒绝也要写审计**（AT-01）

★ 越权被拒必须留痕。SRS FR-AUTH-02 的验收要点就是
  「越权操作被拒绝并记录」。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from services import audit, security
from services.errors import AuthError, ForbiddenError, NotFoundError

from . import (accounts_api, audit_api, auth_api, backup_api, balances_api,
               corrections_api, recognition_api, records_api, tasks_api,
               templates_api)
from .request import Request

Handler = Callable[[Request], "tuple[int, dict]"]


@dataclass(frozen=True)
class Route:
    method: str
    pattern: str                 # 可含 {id} 之类的路径参数
    handler: Handler
    #: 需要的权限，**任意一个满足即可**。空元组表示登录即可，无需额外权限。
    permissions: tuple[str, ...] = ()
    #: 公开接口不需要登录。但**仍然会解析会话**，以便公开接口知道调用者是谁。
    public: bool = False
    #: 显式声明"登录即可，不需要额外权限"。
    #: 有了它，测试才能区分"有意不设权限"和"忘了设权限"。
    any_authenticated: bool = False


ROUTES: tuple[Route, ...] = (
    # -- 公开 ---------------------------------------------------------- #
    Route("GET",  "/api/health",       recognition_api.health,       public=True),
    Route("GET",  "/api/session",      auth_api.session,            public=True),
    Route("POST", "/api/login",        auth_api.login,              public=True),
    Route("POST", "/api/logout",       auth_api.logout,             public=True),
    Route("GET",  "/api/setup/status", auth_api.setup_status,       public=True),
    Route("POST", "/api/setup",        auth_api.setup,              public=True),

    # -- 本人（登录即可，任何角色都能改自己的密码） ---------------------- #
    Route("POST", "/api/me/password",  auth_api.change_password, any_authenticated=True),

    # -- 识别（P1 阶段暂归校验人员；P3 起会绑到具体校验记录上） ---------- #
    Route("GET",  "/api/pick",   recognition_api.pick,   ("verification.create",)),
    Route("POST", "/api/run",    recognition_api.run,    ("verification.create",)),
    Route("POST", "/api/stop",   recognition_api.stop,   ("verification.create",)),
    Route("GET",  "/api/poll",   recognition_api.poll,   ("verification.create",)),
    Route("GET",  "/api/result", recognition_api.result,
          ("verification.view_own", "verification.view_all")),

    # -- 校验记录（P3 持久化 / P4 判定 / P5 复核）------------------------ #
    Route("GET",   "/api/record-options",         records_api.options,
          ("verification.create", "record.query")),
    Route("POST",  "/api/records",                records_api.create,
          ("verification.create",)),
    Route("GET",   "/api/records",                records_api.list_records,
          ("verification.view_own", "verification.view_all")),
    # ★ trend / nominals 必须排在 {id} 之前，否则会被当成记录 id
    Route("GET",   "/api/records/trend",          records_api.trend,
          ("record.trend",)),
    Route("GET",   "/api/records/nominals",       records_api.nominals,
          ("record.trend",)),
    Route("GET",   "/api/records/{id}",           records_api.detail,
          ("verification.view_own", "verification.view_all")),
    Route("POST",  "/api/records/{id}/conditions", records_api.conditions,
          ("verification.edit_own", "verification.confirm")),
    Route("PATCH", "/api/records/{id}/remark",     records_api.update_remark,
          ("verification.edit_own",)),
    Route("PATCH", "/api/records/{id}/measurements", records_api.measurements,
          ("verification.edit_own",)),
    Route("POST", "/api/records/{id}/operator-verification", records_api.verify_operator,
          ("verification.edit_own",)),
    Route("POST", "/api/records/{id}/pdfs", records_api.archive_pdf, ("record.export_pdf",)),
    Route("POST", "/api/pdf-exports", records_api.export_pdf, ("record.export_pdf",)),
    Route("GET", "/api/pdf-exports", records_api.export_history, ("record.export_pdf",)),
    Route("GET", "/api/pdfs/{id}", records_api.download_pdf,
          ("verification.view_own", "verification.view_all")),
    Route("GET", "/api/records/{id}/versions/{version}", records_api.revision,
          ("verification.view_own", "verification.view_all")),
    Route("POST",  "/api/records/{id}/submit",    records_api.submit,
          ("verification.submit",)),
    Route("POST",  "/api/records/{id}/corrections", corrections_api.request_correction,
          ("correction.request",)),
    Route("GET",   "/api/corrections",            corrections_api.list_corrections,
          ("correction.approve",)),
    Route("GET",   "/api/corrections/{id}",       corrections_api.detail,
          ("correction.approve",)),
    Route("POST",  "/api/corrections/{id}/approve", corrections_api.approve,
          ("correction.approve",)),
    Route("POST",  "/api/corrections/{id}/reject",  corrections_api.reject,
          ("correction.approve",)),
    Route("POST",  "/api/records/{id}/confirm",   records_api.confirm,
          ("verification.confirm",)),
    Route("POST",  "/api/records/{id}/reject",    records_api.reject,
          ("verification.reject",)),

    # -- 天平清单 / 砝码套装（FR-CFG-01）--------------------------------- #
    Route("GET",   "/api/balances",               balances_api.list_balances,
          ("balance.manage",)),
    Route("POST",  "/api/balances",               balances_api.create_balance,
          ("balance.manage",)),
    Route("PATCH", "/api/balances/{id}",          balances_api.update_balance,
          ("balance.manage",)),
    Route("POST",  "/api/balances/{id}/status",   balances_api.set_balance_status,
          ("balance.manage",)),
    Route("GET",   "/api/weight-sets",            balances_api.list_weight_sets,
          ("weight_set.manage",)),
    Route("POST",  "/api/weight-sets",            balances_api.create_weight_set,
          ("weight_set.manage",)),
    Route("PATCH", "/api/weight-sets/{id}",       balances_api.update_weight_set,
          ("weight_set.manage",)),
    Route("POST",  "/api/weight-sets/{id}/status", balances_api.set_weight_set_status,
          ("weight_set.manage",)),

    # -- 记录模板 ---------------------------------------------------------- #
    Route("GET",   "/api/templates",              templates_api.list_templates,
          ("template.read",)),
    Route("POST",  "/api/templates",              templates_api.create_template,
          ("template.manage",)),
    Route("GET",   "/api/templates/{id}",         templates_api.get_template,
          ("template.read",)),
    Route("PATCH", "/api/templates/{id}",         templates_api.save_template,
          ("template.manage",)),
    Route("POST",  "/api/templates/{id}/status",  templates_api.set_status,
          ("template.manage",)),

    # -- 人员与权限（FR-PER-01）------------------------------------------ #
    Route("GET",   "/api/users",                 accounts_api.list_users,     ("user.view",)),
    Route("POST",  "/api/users",                 accounts_api.create_user,    ("user.create",)),
    Route("PATCH", "/api/users/{id}",            accounts_api.update_user,    ("user.edit",)),
    Route("POST",  "/api/users/{id}/status",     accounts_api.set_status,     ("user.disable",)),
    Route("POST",  "/api/users/{id}/password",   accounts_api.reset_password,
          ("user.reset_password",)),

    # -- 审计日志（FR-AUD-01）-------------------------------------------- #
    Route("GET",   "/api/audit",                 audit_api.query,             ("audit.view",)),

    # -- 备份（NFR-REL-02）----------------------------------------------- #
    Route("GET",   "/api/backups",               backup_api.list_backups,     ("backup.run",)),
    Route("POST",  "/api/backups",               backup_api.create_backup,    ("backup.run",)),

    # -- 识别任务监控（网页，管理员/复核人员） ---------------------------- #
    Route("GET",   "/api/tasks",                 tasks_api.list_tasks,        ("task.monitor",)),
)


def match_path(pattern: str, path: str) -> dict[str, str] | None:
    """把 ``/api/users/{id}`` 这样的模式与实际路径对上。返回路径参数或 None。"""
    if "{" not in pattern:
        return {} if pattern == path else None

    pattern_parts = pattern.strip("/").split("/")
    path_parts = path.strip("/").split("/")
    if len(pattern_parts) != len(path_parts):
        return None

    params: dict[str, str] = {}
    for expected, actual in zip(pattern_parts, path_parts):
        if expected.startswith("{") and expected.endswith("}"):
            params[expected[1:-1]] = actual
        elif expected != actual:
            return None
    return params


def find_route(method: str, path: str) -> tuple[Route, dict[str, str]] | None:
    for route in ROUTES:
        if route.method != method:
            continue
        params = match_path(route.pattern, path)
        if params is not None:
            return route, params
    return None


def dispatch(request: Request) -> tuple[int, dict]:
    """把请求分发给对应的处理函数。返回 ``(状态码, 响应体)``。"""
    found = find_route(request.method, request.path)
    if found is None:
        raise NotFoundError(f"未知接口：{request.method} {request.path}")

    route, params = found
    request.body = {**request.body, "_params": params}

    # ② 登录检查
    if not route.public and request.actor is None:
        raise AuthError("请先登录")

    # ③ 权限检查
    if route.permissions:
        role = (request.actor or {}).get("role", "")
        if not any(security.has_permission(role, p) for p in route.permissions):
            audit.record(
                request.db,
                action="access_denied",
                result="denied",
                actor=request.actor,
                target_type="api",
                target_id=f"{request.method} {request.path}",
                detail=(f"缺少权限 {' 或 '.join(route.permissions)}"
                        f"（角色 {security.role_label(role) or '未登录'}）"),
                client_ip=request.client_ip,
            )
            raise ForbiddenError(
                f"当前角色（{security.role_label(role) or '未登录'}）"
                f"没有执行该操作的权限")

    return route.handler(request)


def public_routes() -> list[Route]:
    """公开接口清单。给测试用，确认没有把敏感接口暴露出去。"""
    return [r for r in ROUTES if r.public]


def permission_of(method: str, path: str) -> tuple[str, ...]:
    """查某个接口需要什么权限。给测试用。"""
    found = find_route(method, path)
    return found[0].permissions if found else ()
