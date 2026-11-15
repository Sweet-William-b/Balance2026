"""HTTP 接口层。

★ 规则：这一层只做**参数校验与异常转换**，不含业务逻辑。
★ 规则：这一层**不依赖 http.server** —— 服务端把原始请求打包成
   :class:`~api.request.Request` 传进来，所以 API 可以在测试里直接调用。

看 :data:`api.routes.ROUTES` 就知道系统暴露了哪些接口、各自要什么权限。

注意：本包与 services/ 都是**顶层包**，彼此之间必须用**绝对导入**
（``from services import auth``），不能用 ``from ..services import`` ——
顶层包没有"上一级"，那样会抛 "attempted relative import beyond top-level package"。
"""

from .request import Request
from . import (accounts_api, audit_api, auth_api, backup_api, balances_api,
               recognition_api, records_api, routes, templates_api)

__all__ = ["Request", "accounts_api", "audit_api", "auth_api", "backup_api",
           "balances_api", "recognition_api", "records_api", "routes",
           "templates_api"]
