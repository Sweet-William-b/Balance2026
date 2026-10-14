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

from . import auth_api, recognition_api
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
)

# ★ 人员管理（/api/users …，对应 FR-PER-01）已随管理员页面一并移除。
#   角色、权限矩阵、菜单结构都还在（services/security.py），
#   等那一页重新纳入范围时，把路由和 api/accounts_api.py 一并加回来即可。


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
