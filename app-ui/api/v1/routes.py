"""v1 路由表、鉴权门与协议错误体。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from services.errors import (
    AuthError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    PayloadTooLargeError,
    RequestFormatError,
    ServiceError,
    UnsupportedMediaTypeError,
    ValidationError,
)

from ..request import Request
from . import auth_api, guard, meta_api, records_api, tasks_api

Handler = Callable[[Request], "tuple[int, dict]"]


@dataclass(frozen=True)
class Route:
    method: str
    pattern: str
    handler: Handler
    #: 手机端权限码（见 services/security.MOBILE_PERMISSIONS）
    permission: str | None = None
    public: bool = False


ROUTES: tuple[Route, ...] = (
    Route("GET",  "/api/v1/health",        auth_api.health, public=True),
    Route("POST", "/api/v1/auth/login",    auth_api.login,  public=True),
    Route("GET",  "/api/v1/auth/me",       auth_api.me),
    Route("POST", "/api/v1/auth/logout",   auth_api.logout),

    Route("GET",  "/api/v1/upload-policy", meta_api.upload_policy),
    Route("GET",  "/api/v1/balances",      meta_api.balances,  "balance:read"),
    Route("GET",  "/api/v1/weight-sets",   meta_api.weight_sets, "weight_set:read"),

    Route("POST", "/api/v1/tasks",         tasks_api.requires_multipart, "task:create"),
    Route("POST", "/api/v1/tasks/local",   tasks_api.create_local, "task:create"),
    Route("GET",  "/api/v1/tasks",         tasks_api.list_tasks, "task:read"),
    Route("POST", "/api/v1/tasks/{id}/start-time", tasks_api.finalize, "task:create"),
    Route("POST", "/api/v1/tasks/{id}/cancel", tasks_api.cancel, "task:create"),
    Route("GET",  "/api/v1/tasks/{id}",    tasks_api.get_task, "task:read"),

    Route("GET",  "/api/v1/records",       records_api.list_records, "record:read"),
    Route("GET",  "/api/v1/records/{id}",  records_api.get_record, "record:read"),
    Route("PATCH", "/api/v1/records/{id}/measurements", records_api.edit_measurements, "record:edit"),
    Route("PATCH", "/api/v1/records/{id}/conditions", records_api.set_conditions, "record:edit"),
    Route("POST", "/api/v1/records/{id}/operator-verification", records_api.verify_operator, "record:edit"),
    Route("POST", "/api/v1/records/{id}/submit", records_api.submit, "record:submit"),
)


def match_path(pattern: str, path: str) -> dict[str, str] | None:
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
    found = find_route(request.method, request.path)
    if found is None:
        raise NotFoundError(f"未知接口：{request.method} {request.path}")

    route, params = found
    request.body = {**request.body, "_params": params}

    if not route.public:
        guard.require(request, route.permission)

    return route.handler(request)


# --------------------------------------------------------------------------- #
# 协议错误体
# --------------------------------------------------------------------------- #
_HTTP_BY_CODE = {
    "validation_error": 422,
    "bad_request": 400,
    "unauthorized": 401,
    "forbidden": 403,
    "not_found": 404,
    "conflict": 409,
    "payload_too_large": 413,
    "unsupported_media_type": 415,
}

_ERROR_BY_CODE = {
    "validation_error": "INVALID_ARGUMENT",
    "bad_request": "INVALID_REQUEST",
    "unauthorized": "AUTH_REQUIRED",
    "forbidden": "FORBIDDEN",
    "not_found": "NOT_FOUND",
    "conflict": "CONFLICT",
    "payload_too_large": "FILE_TOO_LARGE",
    "unsupported_media_type": "VIDEO_FORMAT_UNSUPPORTED",
}


def error_response(exc: BaseException, request_id: str) -> tuple[int, dict]:
    """把内部异常翻译成协议错误体。"""
    if isinstance(exc, ValidationError):
        status, code = 422, "INVALID_ARGUMENT"
    elif isinstance(exc, RequestFormatError):
        status, code = 400, "INVALID_REQUEST"
    elif isinstance(exc, PayloadTooLargeError):
        status, code = 413, "FILE_TOO_LARGE"
    elif isinstance(exc, UnsupportedMediaTypeError):
        status, code = 415, "VIDEO_FORMAT_UNSUPPORTED"
    elif isinstance(exc, AuthError):
        status, code = 401, "AUTH_REQUIRED"
    elif isinstance(exc, ForbiddenError):
        status, code = 403, "FORBIDDEN"
    elif isinstance(exc, NotFoundError):
        status, code = 404, "NOT_FOUND"
    elif isinstance(exc, ConflictError):
        status, code = 409, "CONFLICT"
    elif isinstance(exc, ServiceError):
        status = int(getattr(exc, "http_status", 500) or 500)
        code = _ERROR_BY_CODE.get(getattr(exc, "code", ""), "INTERNAL_ERROR")
    else:
        status, code = 500, "INTERNAL_ERROR"

    message = getattr(exc, "message", None) or str(exc) or "服务器内部错误"
    return status, {
        "error": {
            "code": code,
            "message": message,
            "retryable": status >= 500,
        },
        "request_id": request_id,
    }


def internal_error_response(request_id: str) -> tuple[int, dict]:
    return 500, {
        "error": {
            "code": "INTERNAL_ERROR",
            "message": "服务器内部错误",
            "retryable": True,
        },
        "request_id": request_id,
    }
