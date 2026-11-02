"""业务异常。

★ 服务层只管抛出带语义的异常，**不碰 HTTP**。
   API 层按 ``http_status`` 把它转成响应，这样服务层可以被完整单测。
"""

from __future__ import annotations


class ServiceError(RuntimeError):
    """业务错误的基类。"""

    http_status = 400
    code = "error"

    def __init__(self, message: str, *, code: str | None = None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code


class ValidationError(ServiceError):
    """输入不合法。"""

    http_status = 400
    code = "validation_error"


class AuthError(ServiceError):
    """未登录，或凭据不正确。"""

    http_status = 401
    code = "unauthorized"


class ForbiddenError(ServiceError):
    """已登录但没有权限。"""

    http_status = 403
    code = "forbidden"


class NotFoundError(ServiceError):
    """对象不存在。"""

    http_status = 404
    code = "not_found"


class ConflictError(ServiceError):
    """与当前状态冲突（例如重复初始化、停用最后一个管理员）。"""

    http_status = 409
    code = "conflict"


class RequestFormatError(ServiceError):
    """请求本身不合法（例如请求体不是合法 JSON）。"""

    http_status = 400
    code = "bad_request"


class PayloadTooLargeError(ServiceError):
    """上传文件超过限制。"""

    http_status = 413
    code = "payload_too_large"


class UnsupportedMediaTypeError(ServiceError):
    """上传格式不支持。"""

    http_status = 415
    code = "unsupported_media_type"
