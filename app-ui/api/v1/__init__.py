"""手机端接口（/api/v1）。

与网页端 ``/api`` 的关系
-----------------------
- ``/api`` 是现有网页用的接口，保留不动（Cookie 会话、扁平错误体）。
- ``/api/v1`` 是《天平六组接口协议》的协议层：Bearer 鉴权、统一错误体、
  分页与十进制字符串。业务逻辑仍然复用 services/，不复制一套。
"""

from . import auth_api, meta_api, records_api, routes, tasks_api

__all__ = ["auth_api", "meta_api", "records_api", "routes", "tasks_api"]
