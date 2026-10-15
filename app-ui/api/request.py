"""API 层用到的请求上下文。

★ 这里刻意**不依赖 http.server**。服务端负责把原始请求打包成 :class:`Request`，
  api 模块只认这个结构。好处是 API 层可以在测试里直接构造请求调用，
  不需要真的起一个 HTTP 服务。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from pathlib import Path

from db import SQLiteDatabase

from services.errors import ValidationError


@dataclass(frozen=True)
class FileResponse:
    path: Path
    mime: str
    filename: str | None = None


@dataclass(frozen=True)
class DownloadResponse:
    data: bytes
    mime: str
    filename: str


@dataclass
class Request:
    """一次 API 调用。"""

    db: SQLiteDatabase
    method: str
    path: str
    query: dict[str, list[str]] = field(default_factory=dict)
    body: dict[str, Any] = field(default_factory=dict)
    token: str | None = None
    client_ip: str = ""
    user_agent: str = ""
    #: 请求是否来自本机（用于限制初始化接口）
    is_local: bool = False
    #: 已登录用户。由权限门在分发前填好；公开接口为 None
    actor: dict | None = None

    # -- 参数读取 ------------------------------------------------------- #
    def q(self, name: str, default: str | None = None) -> str | None:
        """读查询参数（第一个值）。"""
        values = self.query.get(name)
        return values[0] if values else default

    def q_int(self, name: str, default: int | None = None) -> int | None:
        raw = self.q(name)
        if raw is None or raw == "":
            return default
        try:
            return int(raw)
        except ValueError as exc:
            raise ValidationError(f"参数 {name} 必须是整数") from exc

    def q_bool(self, name: str, default: bool | None = None) -> bool | None:
        raw = self.q(name)
        if raw is None or raw == "":
            return default
        return raw.lower() in ("1", "true", "yes", "on")

    def get(self, name: str, default: Any = None) -> Any:
        """读请求体字段。"""
        return self.body.get(name, default)

    def need(self, name: str, *, label: str | None = None) -> Any:
        """读必填字段，缺失就抛 :class:`ValidationError`。"""
        value = self.body.get(name)
        if value is None or (isinstance(value, str) and not value.strip()):
            raise ValidationError(f"缺少必填字段：{label or name}")
        return value

    def need_str(self, name: str, *, label: str | None = None) -> str:
        return str(self.need(name, label=label))

    def path_param(self, name: str) -> str:
        """读路径参数。由路由在分发前放进 ``body['_params']``。"""
        params = self.body.get("_params") or {}
        value = params.get(name)
        if value is None:
            raise ValidationError(f"路径缺少参数：{name}")
        return str(value)
