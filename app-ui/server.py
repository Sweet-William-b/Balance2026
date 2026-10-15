"""天平校验识别 —— 本地界面服务。

把 ``ui/`` 里的静态页面和 JSON API 提供给浏览器。只用 Python 标准库。

    python server.py                 # 起服务，浏览器手动打开打印出的地址
    python server.py --open          # 起服务并自动打开浏览器
    python server.py --port 8771     # 换端口

本文件只做三件事
----------------
1. 启动时建库 / 升级（``db.bootstrap()``）
2. 把原始 HTTP 请求打包成 :class:`api.request.Request`
3. 调用 :func:`api.routes.dispatch`，把结果或异常转成响应

**路由与权限判定全在 ``api/routes.py`` 里**，本文件不含任何业务判断。

实现进度
--------
P0   数据库结构、连接层、迁移器
P1/P3/P6   认证、人员、受控台账、九次证据草稿与任务恢复
"""

from __future__ import annotations

import argparse
import json
import os
import posixpath
import re
import sys
import traceback
import webbrowser
from http.cookies import SimpleCookie
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse, quote

import job
from api import routes as api_routes
from api.request import Request, FileResponse, DownloadResponse
from db import DatabaseError, bootstrap, get_db, set_db
from services import accounts as accounts_service
from services import auth as auth_service
from services import security
from services.errors import ServiceError

HERE = Path(__file__).resolve().parent
UI_DIR = HERE / "ui"
RUNS_DIR = job.RUNS_DIR

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8770

CURRENT_PHASE = "人员、受控配置与九次证据草稿"

#: 会话 Cookie 名
SESSION_COOKIE = "balance_session"

#: 本机地址（初始化接口只允许从这里访问）
LOCAL_ADDRESSES = ("127.0.0.1", "::1", "localhost")


class Handler(SimpleHTTPRequestHandler):
    """静态文件 + API。静态文件交给 ``SimpleHTTPRequestHandler``（``directory=ui/``），

    以 ``/api/`` 开头的路径走 :func:`api.routes.dispatch`。
    """

    server_version = "BalanceUI/0.2"
    protocol_version = "HTTP/1.1"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(UI_DIR), **kwargs)

    def finish(self):
        try:
            super().finish()
        finally:
            get_db().close()

    def handle(self):
        try:
            super().handle()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass  # 浏览器关闭或跳转时中断 keep-alive，不作为服务错误刷日志。

    # 标准库默认不给 HTML/CSS/JS 带 charset，客户端可能按单字节解码而把中文弄乱。
    # 明确声明 UTF-8（页面里的 <meta charset> 只管 HTML，管不到 CSS/JS）。
    _CHARSET_TYPES = {
        ".html": "text/html; charset=utf-8",
        ".htm":  "text/html; charset=utf-8",
        ".css":  "text/css; charset=utf-8",
        ".js":   "application/javascript; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".svg":  "image/svg+xml; charset=utf-8",
    }

    def guess_type(self, path):
        ext = posixpath.splitext(str(path))[1].lower()
        if ext in self._CHARSET_TYPES:
            return self._CHARSET_TYPES[ext]
        return super().guess_type(path)

    # ------------------------------------------------------------------ #
    # 响应
    # ------------------------------------------------------------------ #
    def send_json(self, payload: dict, status: int = 200,
                  *, cookies: list[str] | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for cookie in cookies or ():
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(body)

    # ------------------------------------------------------------------ #
    # 请求
    # ------------------------------------------------------------------ #
    def read_json_body(self) -> dict:
        from services.errors import ValidationError
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError as exc:
            raise ValidationError("Content-Length 必须是非负整数") from exc
        if not 0 <= length <= 1024 * 1024:
            raise ValidationError("请求体过大或长度无效，最大 1 MiB")
        if not length:
            return {}
        raw = self.rfile.read(length)
        if not raw.strip():
            return {}
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            from services.errors import ValidationError
            raise ValidationError(f"请求体不是合法的 JSON：{exc}") from exc
        if not isinstance(parsed, dict):
            raise ValidationError("请求体需为 JSON 对象")
        return parsed

    def send_file(self, file, *, head=False):
        # 文件路径由已鉴权记录的索引提供，不接受客户端任意路径。
        with file.path.open("rb") as source:
            size = file.path.stat().st_size
            start, end, status = 0, size - 1, 200
            requested = self.headers.get("Range")
            if requested:
                match = re.fullmatch(r"bytes=(\d*)-(\d*)", requested.strip())
                valid = match is not None and any(match.groups()) and size > 0
                if valid:
                    first, last = match.groups()
                    if first:
                        start = int(first); end = min(int(last), size-1) if last else size-1
                    else:
                        start = max(0, size-int(last)); end = size-1
                    valid = 0 <= start <= end < size
                if not valid:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                status = 206
            length = max(0, end-start+1)
            self.send_response(status)
            self.send_header("Content-Type", file.mime)
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "private, no-store")
            if file.filename:
                self.send_header("Content-Disposition", "attachment; filename*=UTF-8''"+quote(file.filename, safe=""))
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if head:
                return
            source.seek(start)
            while length:
                block = source.read(min(1024*1024, length))
                if not block:
                    break
                self.wfile.write(block); length -= len(block)

    def session_token(self) -> str | None:
        """从 Cookie 里取会话令牌。"""
        header = self.headers.get("Cookie")
        if not header:
            return None
        jar = SimpleCookie()
        try:
            jar.load(header)
        except Exception:                       # noqa: BLE001 - 坏 Cookie 当没登录
            return None
        morsel = jar.get(SESSION_COOKIE)
        return morsel.value if morsel and morsel.value else None

    def client_ip(self) -> str:
        return (self.client_address[0] if self.client_address else "") or ""

    def is_local(self) -> bool:
        return self.client_ip() in LOCAL_ADDRESSES

    def build_request(self, method: str, body: dict | None = None) -> Request:
        parsed = urlparse(self.path)
        request = Request(
            db=get_db(),
            method=method,
            path=parsed.path,
            query=parse_qs(parsed.query),
            body=body or {},
            token=self.session_token(),
            client_ip=self.client_ip(),
            user_agent=(self.headers.get("User-Agent") or "")[:255],
            is_local=self.is_local(),
        )
        # ① 解析会话：无论接口公开与否都做，公开接口也要知道是谁在调
        resolved = auth_service.resolve(request.db, request.token)
        if resolved is not None:
            request.actor = resolved["user"]
        return request

    # ------------------------------------------------------------------ #
    # API 分发
    # ------------------------------------------------------------------ #
    def handle_api(self, method: str) -> None:
        try:
            body = self.read_json_body() if method in ("POST", "PATCH", "PUT") else {}
            request = self.build_request(method, body)
            status, payload = api_routes.dispatch(request)
            if isinstance(payload, FileResponse):
                return self.send_file(payload, head=method == "HEAD")
            if isinstance(payload, DownloadResponse):
                self.send_response(status)
                self.send_header("Content-Type", payload.mime)
                self.send_header("Content-Length", str(len(payload.data)))
                self.send_header("Content-Disposition", "attachment; filename*=UTF-8''"+quote(payload.filename, safe=""))
                self.send_header("Cache-Control", "private, no-store")
                self.end_headers()
                self.wfile.write(payload.data)
                return
            cookies = self.cookies_for(request, status, payload)
            return self.send_json(payload, status=status, cookies=cookies)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return  # 视频跳转或关闭页面时浏览器主动断开。
        except ServiceError as exc:
            if isinstance(exc, ServiceError) and getattr(exc, "code", "") == "unauthorized":
                # 未登录时顺手清掉坏 Cookie，免得浏览器一直带着
                return self.send_json({"error": exc.code, "message": exc.message},
                                      status=exc.http_status,
                                      cookies=[self.clear_cookie()])
            return self.send_json({"error": exc.code, "message": exc.message},
                                  status=exc.http_status)
        except DatabaseError as exc:
            return self.send_json({"error": "database_error", "message": str(exc)}, 500)
        except Exception as exc:                # noqa: BLE001 - 兜底，别让服务挂掉
            traceback.print_exc()
            return self.send_json(
                {"error": "internal_error",
                 "message": f"{type(exc).__name__}: {exc}"}, 500)
        finally:
            get_db().close()

    def cookies_for(self, request: Request, status: int, payload: dict) -> list[str]:
        """登录成功下发会话 Cookie，退出时清掉。"""
        if request.path == "/api/login" and status == 200 and payload.get("token"):
            return [self.session_cookie(payload["token"], payload.get("expiresAt"))]
        if request.path == "/api/logout":
            return [self.clear_cookie()]
        return []

    def session_cookie(self, token: str, expires_at: str | None) -> str:
        # HttpOnly：JS 读不到，降低 XSS 后果
        # SameSite=Lax：挡住跨站请求伪造
        # 不加 Secure —— 内网是明文 HTTP，加了浏览器就不会回传
        parts = [f"{SESSION_COOKIE}={token}", "Path=/", "HttpOnly", "SameSite=Lax"]
        return "; ".join(parts)

    def clear_cookie(self) -> str:
        return f"{SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"

    # ------------------------------------------------------------------ #
    # 路由入口
    # ------------------------------------------------------------------ #
    def do_GET(self) -> None:  # noqa: N802  (标准库要求的命名)
        if urlparse(self.path).path.startswith("/api/"):
            return self.handle_api("GET")
        return super().do_GET()

    def do_POST(self) -> None:  # noqa: N802
        if urlparse(self.path).path.startswith("/api/"):
            return self.handle_api("POST")
        self.send_json({"error": "not_found", "message": "只支持 GET 和 POST"}, 404)

    def do_HEAD(self) -> None:
        if urlparse(self.path).path.startswith("/api/"):
            return self.handle_api("HEAD")
        return super().do_HEAD()

    def do_PATCH(self) -> None:  # noqa: N802
        if urlparse(self.path).path.startswith("/api/"):
            return self.handle_api("PATCH")
        self.send_json({"error": "not_found", "message": "只支持 GET 和 POST"}, 404)

    # 让控制台输出克制一点
    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        sys.stderr.write(f"[ui] {self.address_string()} {fmt % args}\n")


# --------------------------------------------------------------------------- #
# 启动
# --------------------------------------------------------------------------- #
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--host", default=DEFAULT_HOST, help=f"监听地址（默认 {DEFAULT_HOST}）")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"端口（默认 {DEFAULT_PORT}）")
    parser.add_argument("--open", action="store_true", help="启动后自动打开浏览器")
    args = parser.parse_args(argv)

    index = UI_DIR / "index.html"
    if not index.is_file():
        print(f"找不到界面文件：{index}", file=sys.stderr)
        return 2

    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    from instance_lock import InstanceLock
    try:
        instance = InstanceLock()
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 3

    # 建库 / 升级。已有数据库且结构有变化时会自动先备份。
    try:
        info = bootstrap()
    except DatabaseError as exc:
        print(f"数据库初始化失败：{exc}", file=sys.stderr)
        return 4
    except Exception as exc:                     # noqa: BLE001
        print(f"数据库初始化异常：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 4

    db = get_db()
    set_db(db)

    # 内置初始账户：只在库里一个账户都没有时才创建（幂等，每次启动都会调用）
    try:
        seeded = accounts_service.seed_initial_accounts(db)
    except DatabaseError as exc:
        print(f"内置账户创建失败：{exc}", file=sys.stderr)
        return 4

    try:
        server = ThreadingHTTPServer((args.host, args.port), Handler)
    except OSError as exc:
        print(f"无法监听 {args.host}:{args.port} —— {exc}", file=sys.stderr)
        print(f"换一个端口试试：python server.py --port {args.port + 1}", file=sys.stderr)
        return 3

    from services import catalog
    from models import records
    catalog.seed_f001(db)
    records.recover_runs(db)
    db.close()

    url = f"http://{args.host}:{server.server_port}/"
    print(f"界面地址：{url}")
    print(f"数据库　：{info['path']}（结构版本 {info['version']}）")
    # ★ 这一行是故意打出来的：文件选择对话框会用 %USERPROFILE% 下的
    #   外壳文件夹（Desktop 等）填左侧导航栏 —— 如果这个值被改到了别处，
    #   点「选择视频」就会弹「位置不可用」。打出来便于一眼看出问题。
    print(f"用户目录：{os.environ.get('USERPROFILE') or os.environ.get('HOME') or '—'}")
    if info["applied"]:
        print(f"已应用迁移：{', '.join('v' + str(v) for v in info['applied'])}")
    if seeded:
        print(f"内置账户：{'、'.join(seeded)}")
        print(f"初始口令：{security.DEFAULT_PASSWORD}　⚠ 交付后请立即修改")
    elif auth_service.setup_required(db):
        print("提示　　：系统内没有任何账户，请在服务器本机打开页面创建管理员。")
    if args.host not in LOCAL_ADDRESSES:
        print(f"⚠ 正在监听 {args.host} —— 同网段都可访问，而本服务没有 TLS。", file=sys.stderr)
    print("停止服务：Ctrl+C")
    if args.open:
        webbrowser.open(url)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        task = job.current()
        if task and task.status == "running":
            task.stop()
            task.completed.wait(15)
        server.server_close()
        try:
            db.close_all()
        except Exception:                        # noqa: BLE001
            pass
        instance.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
