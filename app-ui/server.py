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
P1   认证与权限（当前）：登录、会话、三类角色、人员管理、越权留痕
"""

from __future__ import annotations

import argparse
import errno
from html import escape
import ipaddress
import socket
import json
import os
import posixpath
import re
import sys
import threading
import traceback
import uuid
import webbrowser
from http.cookies import SimpleCookie
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlencode, urlparse

import job
from api import routes as api_routes
from api import v1 as api_v1
from api.request import Request
from db import DatabaseError, bootstrap, get_db, set_db
from db.init_ledger import init_ledger
from services import accounts as accounts_service
from services import auth as auth_service
from services import media as media_service
from services import record_print
from services import video_preview
from services import security
from services import tasks as tasks_service
from services import templates as template_service
from services.errors import RequestFormatError, ServiceError

HERE = Path(__file__).resolve().parent
UI_DIR = HERE / "ui"
RUNS_DIR = job.RUNS_DIR

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8770


class BalanceHTTPServer(ThreadingHTTPServer):
    # Winsock SO_REUSEADDR allows a wildcard and loopback socket to listen
    # concurrently. The browser may then reach the wrong Balance instance.
    allow_reuse_address = sys.platform != "win32"

    def server_bind(self):
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            host, port = self.server_address
            if port and host in ("127.0.0.1", "0.0.0.0", "localhost", ""):
                # Older packages did not bind exclusively. Check a preexisting
                # loopback-reachable listener before trying the exclusive bind.
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                    probe.settimeout(0.5)
                    if probe.connect_ex(("127.0.0.1", port)) == 0:
                        raise OSError(errno.EADDRINUSE, "127.0.0.1 已有服务在监听")
        super().server_bind()


def _pairing_address(value: str) -> bool:
    try:
        addr = ipaddress.IPv4Address(value)
    except ValueError:
        return False
    return not (addr.is_loopback or addr.is_link_local or addr.is_unspecified or addr.is_multicast)


def _pairing_interfaces() -> dict[str, str]:
    try:
        import psutil

        stats = psutil.net_if_stats()
        return {item.address: name for name, addresses in psutil.net_if_addrs().items()
                if name in stats and stats[name].isup
                for item in addresses if item.family == socket.AF_INET}
    except (ImportError, OSError):
        try:
            return dict.fromkeys(socket.gethostbyname_ex(socket.gethostname())[2], "")
        except OSError:
            return {}


CURRENT_PHASE = "P1 · 认证与权限"

#: 会话 Cookie 名
SESSION_COOKIE = "balance_session"

#: 本机地址（初始化接口只允许从这里访问）
LOCAL_ADDRESSES = ("127.0.0.1", "::1", "localhost")


def _parse_range(header: str, size: int) -> tuple[int, int]:
    """解析单段 Range；非法/多段/越界抛 ValueError。"""
    text = (header or "").strip()
    if not text.lower().startswith("bytes="):
        raise ValueError("unsupported range")
    spec = text[6:].strip()
    if not spec or "," in spec:
        raise ValueError("multiple ranges")
    if size <= 0:
        raise ValueError("empty file")

    start_text, sep, end_text = spec.partition("-")
    if not sep:
        raise ValueError("bad range")
    if start_text == "":
        suffix = int(end_text)
        if suffix <= 0:
            raise ValueError("bad suffix")
        start = max(0, size - suffix)
        end = size - 1
    else:
        start = int(start_text)
        end = int(end_text) if end_text else size - 1
        if start < 0 or start >= size or start > end:
            raise ValueError("out of range")
        end = min(end, size - 1)
    return start, end


class Handler(SimpleHTTPRequestHandler):
    """静态文件 + API。静态文件交给 ``SimpleHTTPRequestHandler``（``directory=ui/``），

    以 ``/api/`` 开头的路径走 :func:`api.routes.dispatch`。
    """

    server_version = "BalanceUI/0.2"
    protocol_version = "HTTP/1.1"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(UI_DIR), **kwargs)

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
                  *, cookies: list[str] | None = None,
                  headers: dict[str, str] | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        for cookie in cookies or ():
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(body)

    # ------------------------------------------------------------------ #
    # 请求
    # ------------------------------------------------------------------ #
    def read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        raw = self.rfile.read(length)
        if not raw.strip():
            return {}
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RequestFormatError(
                f"请求体不是合法的 JSON：{exc}") from exc
        return parsed if isinstance(parsed, dict) else {"_body": parsed}

    def session_token(self) -> str | None:
        """从 Authorization: Bearer 或 Cookie 里取会话令牌。

        ★ 手机端按协议用 Bearer；网页端继续用 HttpOnly Cookie。
          两者共用 session 表里的同一个令牌，互不影响。
        """
        header = self.headers.get("Authorization") or ""
        if header.lower().startswith("bearer "):
            token = header[7:].strip()
            if token:
                return token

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

    def build_request(self, method: str, body: dict | None = None,
                      *, request_id: str = "") -> Request:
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
            is_same_host=(self.is_local()
                          or self.client_ip() == self.connection.getsockname()[0]),
            request_id=request_id,
        )
        # ① 解析会话：无论接口公开与否都做，公开接口也要知道是谁在调
        resolved = auth_service.resolve(request.db, request.token)
        if resolved is not None:
            request.actor = resolved["user"]
        return request

    # ------------------------------------------------------------------ #
    # 单日记录打印页
    # ------------------------------------------------------------------ #
    def send_html(self, body: str, *, status: int = 200) -> None:
        raw = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(raw)

    def send_print_error(self, status: int, message: str, *, retry: bool = False) -> None:
        from html import escape
        retry_link = "<p><a href=''>重新生成打印页</a></p>" if retry else ""
        self.send_html(
            "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'>"
            "<title>无法导出</title></head><body style='font-family:sans-serif;"
            "padding:40px;color:#000'><h1 style='font-size:20px'>无法导出</h1>"
            f"<p>{escape(message)}</p>{retry_link}</body></html>", status=status)

    def handle_print_record(self) -> None:
        parsed = urlparse(self.path)
        match = re.match(r"^/print/records/([^/?#]+)/?$", parsed.path)
        if not match:
            return self.send_print_error(404, "打印地址不合法")
        try:
            request = self.build_request("GET")
            if request.actor is None:
                return self.send_print_error(401, "请先登录")
            record_id = unquote(match.group(1))
            html = record_print.render_for_record(
                request.db, actor=request.actor, record_id=record_id,
                client_ip=request.client_ip)
            return self.send_html(html)
        except ServiceError as exc:
            return self.send_print_error(
                getattr(exc, "http_status", 400), exc.message)
        except Exception:                       # noqa: BLE001
            traceback.print_exc()
            return self.send_print_error(500, "生成打印页失败。恢复后可重新生成；失败原因可在审计日志中查看。",
                                         retry=True)

    # ------------------------------------------------------------------ #
    # 原始视频流
    # ------------------------------------------------------------------ #
    def handle_video(self, method: str) -> None:
        parsed = urlparse(self.path)
        match = re.match(r"^/api/(records|video-previews|tasks)/([^/]+)/video$", parsed.path)
        if not match:
            return self.send_json({"error": "not_found", "message": "视频地址不合法"}, 404)

        try:
            request = self.build_request(method)
            if request.actor is None:
                return self.send_json(
                    {"error": "unauthorized", "message": "请先登录"}, 401)
            kind, identifier = match.group(1), unquote(match.group(2))
            if kind == "video-previews":
                video = video_preview.selected_video(request.actor, identifier)
            elif kind == "tasks":
                video = video_preview.task_video(request.db, request.actor, identifier)
            else:
                video = media_service.get_video(request.db, identifier, request.actor)
            download = (parse_qs(parsed.query).get("download") or [""])[0] == "1"
            return self.send_video(video, method=method, download=download)
        except ServiceError as exc:
            return self.send_json(
                {"error": getattr(exc, "code", "error"), "message": exc.message},
                getattr(exc, "http_status", 400))
        except Exception:                       # noqa: BLE001 - 兜底
            traceback.print_exc()
            return self.send_json(
                {"error": "internal_error", "message": "视频读取失败"}, 500)

    def send_video(self, video: dict, *, method: str, download: bool) -> None:
        path: Path = video["path"]
        size = int(video["sizeBytes"])
        mime = video["mime"]
        start, end = 0, max(0, size - 1)
        status = 200
        range_header = self.headers.get("Range")

        if range_header:
            try:
                start, end = _parse_range(range_header, size)
                status = 206
            except ValueError:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

        length = max(0, end - start + 1) if size else 0
        filename = video["name"].replace('"', "")
        ascii_filename = filename.encode("ascii", "ignore").decode("ascii")
        if not ascii_filename or ascii_filename.startswith("."):
            ascii_filename = "video" + path.suffix.lower()
        disposition = "attachment" if download else "inline"

        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Disposition",
                         f'{disposition}; filename="{ascii_filename}"; '
                         f"filename*=UTF-8''{quote(filename)}")
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()

        if method == "HEAD" or length == 0:
            return

        try:
            with path.open("rb") as source:
                source.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = source.read(min(65536, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            return

    # ------------------------------------------------------------------ #
    # API 分发
    # ------------------------------------------------------------------ #
    def handle_api(self, method: str) -> None:
        try:
            body = self.read_json_body() if method in ("POST", "PATCH", "PUT") else {}
            request = self.build_request(method, body)
            status, payload = api_routes.dispatch(request)
            cookies = self.cookies_for(request, status, payload)
            return self.send_json(payload, status=status, cookies=cookies)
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

    def cookies_for(self, request: Request, status: int, payload: dict) -> list[str]:
        """登录成功下发会话 Cookie，退出时清掉。"""
        if request.path == "/api/login" and status == 200 and payload.get("token"):
            return [self.session_cookie(payload["token"], payload.get("expiresAt"))]
        if request.path == "/api/logout":
            return [self.clear_cookie()]
        return []

    # ------------------------------------------------------------------ #
    # 手机端 /api/v1
    # ------------------------------------------------------------------ #
    def handle_v1(self, method: str) -> None:
        """协议接口：Bearer 鉴权、统一错误体、X-Request-Id。

        ★ 与旧 ``/api`` 完全分开：旧接口继续返回扁平错误体和 Cookie，
          两端互不影响。
        """
        request_id = "req_" + uuid.uuid4().hex[:12]
        try:
            path = urlparse(self.path).path
            content_type = (self.headers.get("Content-Type") or "").lower()
            if (method == "POST" and path == "/api/v1/tasks"
                    and "multipart/form-data" in content_type):
                # 上传走流式解析，不能先把请求体读成 JSON
                request = self.build_request("POST", {}, request_id=request_id)
                status, payload = api_v1.tasks_api.upload_task(request, self)
            else:
                body = (self.read_json_body()
                        if method in ("POST", "PATCH", "PUT") else {})
                request = self.build_request(method, body, request_id=request_id)
                status, payload = api_v1.routes.dispatch(request)
        except ServiceError as exc:
            status, payload = api_v1.routes.error_response(exc, request_id)
        except DatabaseError:
            status, payload = api_v1.routes.internal_error_response(request_id)
        except Exception:                       # noqa: BLE001 - 兜底
            traceback.print_exc()
            status, payload = api_v1.routes.internal_error_response(request_id)

        self.send_json(payload, status=status, headers={"X-Request-Id": request_id})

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
    def phone_pairing_page(self) -> None:
        host, port = self.server.server_address[:2]
        if host in LOCAL_ADDRESSES:
            return self.send_html("<h1>手机连接</h1><p>请使用 Start-LAN.cmd 启动电脑服务。</p>")
        local_address = self.connection.getsockname()[0]
        interfaces = _pairing_interfaces()
        addresses = interfaces.copy() if host == "0.0.0.0" else {}
        addresses[local_address] = interfaces.get(local_address, "")
        try:
            import segno
        except ImportError:
            return self.send_html("<h1>手机连接</h1><p>当前环境缺少二维码组件，请在手机手动填写局域网地址。</p>")

        cards = []
        for addr in sorted(addresses, key=lambda addr: (addr != local_address, addr)):
            if not _pairing_address(addr):
                continue
            origin = f"http://{addr}:{port}"
            value = "balance2026://connect?" + urlencode({"server": origin})
            png = segno.make_qr(value).png_data_uri(scale=6)
            label = f'<strong>{escape(addresses[addr])}</strong><br>' if addresses[addr] else ""
            cards.append(f'<figure><img src="{escape(png)}" alt="手机连接二维码">'
                         f'<figcaption>{label}{escape(origin)}</figcaption></figure>')
        content = "".join(cards) or "<p>没有发现可用的局域网 IPv4 地址，请检查电脑网络。</p>"
        self.send_html(
            '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>手机连接</title><style>body{font:16px system-ui;margin:32px}'
            'main{display:flex;flex-wrap:wrap}figure{text-align:center;margin:16px}</style>'
            '<h1>手机连接</h1><p>在安卓 App 的“连接电脑”中点“扫一扫”。'
            '扫码成功后 App 会自动保存地址。如果有多个网卡，请选手机所在网络。</p>'
            f'<main>{content}</main><p><a href="/">返回电脑工作台</a></p></html>'
        )

    def do_GET(self) -> None:  # noqa: N802  (标准库要求的命名)
        path = urlparse(self.path).path
        if path == "/phone-connect":
            return self.phone_pairing_page()
        if path.startswith("/print/records/"):
            return self.handle_print_record()
        if path.startswith(("/api/records/", "/api/video-previews/", "/api/tasks/")) and path.endswith("/video"):
            return self.handle_video("GET")
        if path.startswith("/api/v1/"):
            return self.handle_v1("GET")
        if path.startswith("/api/"):
            return self.handle_api("GET")
        return super().do_GET()

    def do_HEAD(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path.startswith(("/api/records/", "/api/video-previews/", "/api/tasks/")) and path.endswith("/video"):
            return self.handle_video("HEAD")
        return super().do_HEAD()

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path.startswith("/api/v1/"):
            return self.handle_v1("POST")
        if path.startswith("/api/"):
            return self.handle_api("POST")
        self.send_json({"error": "not_found", "message": "只支持 GET、POST 和 PATCH"}, 404)

    def do_PATCH(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path.startswith("/api/v1/"):
            return self.handle_v1("PATCH")
        if path.startswith("/api/"):
            return self.handle_api("PATCH")
        self.send_json({"error": "not_found", "message": "只支持 GET、POST 和 PATCH"}, 404)

    # 让控制台输出克制一点
    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        sys.stderr.write(f"[ui] {self.address_string()} {fmt % args}\n")

    def end_headers(self) -> None:
        # 登录页/脚本/样式改了以后，避免浏览器继续拿旧缓存看不到新功能。
        path = urlparse(self.path).path
        if path == "/phone-connect":
            self.send_header("Cache-Control", "no-store")
        elif path.endswith((".html", ".js", ".css")):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()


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
    parser.add_argument("--init-ledger", action="store_true", help="为全新离线库创建初始台账与模板")
    args = parser.parse_args(argv)

    index = UI_DIR / "index.html"
    if not index.is_file():
        print(f"找不到界面文件：{index}", file=sys.stderr)
        return 2

    try:
        server = BalanceHTTPServer((args.host, args.port), Handler)
    except OSError as exc:
        print(f"无法监听端口 {args.port}。请关闭先前的启动窗口或处理占用端口的程序，再启动所需模式。", file=sys.stderr)
        print(str(exc), file=sys.stderr)
        return 3

    with server:
        return serve(server, open_browser=args.open, init_initial_ledger=args.init_ledger)


def serve(server: BalanceHTTPServer, *, open_browser: bool, init_initial_ledger: bool) -> int:
    RUNS_DIR.mkdir(parents=True, exist_ok=True)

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
        with db.transaction():
            seeded = accounts_service.seed_initial_accounts(db)
            if init_initial_ledger and seeded and not db.scalar(
                "SELECT EXISTS(SELECT 1 FROM balance UNION ALL SELECT 1 FROM weight_set)"
            ):
                init_ledger(db)
                template_service.ensure_default(db)
    except (DatabaseError, ServiceError) as exc:
        print(f"初始数据创建失败：{exc}", file=sys.stderr)
        return 4

    host, port = server.server_address
    browser_host = "127.0.0.1" if host in ("0.0.0.0", "") else host
    url = f"http://{browser_host}:{port}/"
    print(f"电脑访问：{url}", flush=True)
    if host not in LOCAL_ADDRESSES:
        print(f"手机连接：{url}phone-connect", flush=True)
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

    if os.environ.get("BALANCE_TASK_WORKER", "1") != "0":
        tasks_service.start_worker(db)
    else:
        print("识别任务工作线程：已禁用（BALANCE_TASK_WORKER=0）")
    if host not in LOCAL_ADDRESSES:
        print(f"⚠ 正在监听 {host} —— 同网段都可访问，而本服务没有 TLS。", file=sys.stderr)
    print("停止服务：Ctrl+C")
    if open_browser:
        threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        tasks_service.stop_worker()
        try:
            db.close_all()
        except Exception:                        # noqa: BLE001
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
