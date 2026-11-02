"""P1 的真实 HTTP 端到端验证。

    ..\\.venv\\Scripts\\python.exe -X utf8 tests\\verify_p1_http.py

★ 与 verify_p1_auth.py 的分工
    verify_p1_auth.py 直接调 dispatch，测的是**业务与权限逻辑**。
    本脚本**真的起一个服务**，用 HTTP 请求打它，测的是单元测试覆盖不到的部分：
      - Cookie 的下发与回传
      - 服务端把请求打包成 Request（含会话解析）
      - 异常 → HTTP 状态码的映射
      - 静态页面能否正常提供

★ 用 BALANCE_DATA_DIR 指向临时目录，**不碰 data/ 下的真实库**。
"""

from __future__ import annotations

import http.cookiejar
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from services.security import DEFAULT_PASSWORD  # noqa: E402

TEMP = APP / ".cache" / "httptest"
PORT = 8799
BASE = f"http://127.0.0.1:{PORT}"

passed = 0
failed = 0
proc: subprocess.Popen | None = None
logfile = None


def check(label: str, ok: bool, detail: str = "") -> None:
    global passed, failed
    if ok:
        passed += 1
        print(f"  ✅ {label}" + (f"  —— {detail}" if detail else ""))
    else:
        failed += 1
        print(f"  ❌ {label}" + (f"  —— {detail}" if detail else ""))


def section(title: str) -> None:
    print("\n" + "=" * 76)
    print(title)
    print("=" * 76)


# --------------------------------------------------------------------------- #
# HTTP 客户端（带 Cookie 罐）
# --------------------------------------------------------------------------- #
jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def api(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(BASE + path, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with opener.open(request, timeout=15) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            return exc.code, json.loads(raw)
        except json.JSONDecodeError:
            return exc.code, {"_raw": raw[:200]}


def raw_get(path: str) -> tuple[int, str, dict]:
    """取原始响应（不过 Cookie 罐），用于检查 Set-Cookie 头。"""
    request = urllib.request.Request(BASE + path)
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.status, response.read().decode("utf-8", "replace"), dict(response.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace"), dict(exc.headers)


def reset_cookies() -> None:
    jar.clear()


def wait_for_server(timeout: float = 40.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            return False                    # 进程已经退了
        try:
            with socket.create_connection(("127.0.0.1", PORT), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.25)
    return False


# --------------------------------------------------------------------------- #
try:
    if TEMP.exists():
        shutil.rmtree(TEMP)
    TEMP.mkdir(parents=True)

    section("① 启动服务")
    env = dict(os.environ)
    env["BALANCE_DATA_DIR"] = str(TEMP)
    env["PYTHONIOENCODING"] = "utf-8"
    logfile = open(TEMP / "server.log", "wb")
    proc = subprocess.Popen(
        [sys.executable, "-X", "utf8", "server.py", "--port", str(PORT)],
        cwd=str(APP), env=env, stdout=logfile, stderr=subprocess.STDOUT,
    )
    up = wait_for_server()
    check("服务已监听", up, f"端口 {PORT}")
    if not up:
        logfile.flush()
        print((TEMP / "server.log").read_text(encoding="utf-8", errors="replace")[-2000:])
        raise SystemExit(1)
    check("数据库建在临时目录", (TEMP / "balance.db").is_file(), str(TEMP / "balance.db"))

    section("② 公开接口不需要登录")
    status, payload = api("GET", "/api/health")
    check("/api/health 返回 200", status == 200, f"status={status}")
    check("  报告未登录", payload.get("authenticated") is False)

    status, payload = api("GET", "/api/session")
    check("/api/session 未登录也返回 200", status == 200, f"status={status}")
    check("  authenticated=false", payload.get("authenticated") is False)
    # ★ 全新安装就已经内置了三个账户，所以**不再需要初始化**
    check("  setupRequired=false（内置账户已存在）",
          payload.get("setupRequired") is False, str(payload.get("setupRequired")))

    section("③ 受保护接口一律 401")
    for method, path in (("GET", "/api/poll"), ("GET", "/api/pick"),
                         ("POST", "/api/run"), ("GET", "/api/result")):
        status, payload = api(method, path, {} if method == "POST" else None)
        check(f"{method} {path} → 401", status == 401, f"status={status}")

    # ★ 人员管理接口是受保护的：未登录应当是 401，而不是"接口不存在"
    status, _ = api("GET", "/api/users")
    check("GET /api/users → 401（需要登录）", status == 401, f"status={status}")

    section("④ 初始化入口已关闭（账户是内置的）")
    status, payload = api("POST", "/api/setup",
                          {"loginName": "someone", "displayName": "某人",
                           "password": "Zz2026xxxx"})
    check("已有内置账户时 /api/setup → 409", status == 409, f"status={status}")
    check("  错误信息可读", "已经初始化" in (payload.get("message") or ""),
          payload.get("message"))

    section("⑤ 内置账户能登录")
    # ★ 三个角色各内置一个账户，装完就能把整条业务链走通。
    for login_name, role, landing in (
        ("admin", "admin", "#/config/users"),
        ("operator", "operator", "#/workbench/overview"),
        ("reviewer", "reviewer", "#/review/pending"),
    ):
        reset_cookies()
        status, payload = api("POST", "/api/login",
                              {"loginName": login_name, "password": DEFAULT_PASSWORD})
        check(f"内置账户 {login_name} 登录成功", status == 200, f"status={status}")
        check(f"  角色正确（{role}）", (payload.get("user") or {}).get("role") == role)
        check(f"  默认入口正确（{landing}）",
              payload.get("landing") == landing, str(payload.get("landing")))

    section("⑥ 登录与 Cookie")
    reset_cookies()
    status, payload = api("POST", "/api/login",
                          {"loginName": "operator", "password": "WrongPass1"})
    check("密码错误 → 401", status == 401, f"status={status}")
    check("  响应里有可读信息", "不正确" in (payload.get("message") or ""),
          payload.get("message"))
    check("  登录失败没有下发 Cookie", len(jar) == 0, f"{len(jar)} 个")

    status, payload = api("POST", "/api/login",
                          {"loginName": "operator", "password": DEFAULT_PASSWORD})
    check("登录成功 → 200", status == 200, f"status={status}")
    check("  服务端下发了会话 Cookie", len(jar) == 1, f"{len(jar)} 个")
    if len(jar):
        cookie = next(iter(jar))
        check("  Cookie 名正确", cookie.name == "balance_session", cookie.name)
        check("  HttpOnly（JS 读不到）", cookie.has_nonstandard_attr("HttpOnly")
              or "httponly" in str(cookie).lower(), str(cookie)[:60])

    section("⑦ 带 Cookie 的会话")
    status, payload = api("GET", "/api/session")
    check("authenticated=true", payload.get("authenticated") is True)
    check("  带回用户名", (payload.get("user") or {}).get("login_name") == "operator")
    check("  带回角色标签", payload.get("roleLabel") == "校验人员",
          str(payload.get("roleLabel")))
    check("  默认入口 = 工作台概览",
          payload.get("landing") == "#/workbench/overview", str(payload.get("landing")))
    menu = payload.get("menu") or []
    check("  带回完整目录（3 组）", len(menu) == 3, f"{len(menu)} 组")
    items = [i for g in menu for i in g["items"]]
    check("  目录共 13 项（所有角色看到的都一样）", len(items) == 13, f"{len(items)} 项")
    check("  校验人员可用 5 项", sum(1 for i in items if i["enabled"]) == 5)
    check("  返回体不含密码字段",
          not any(k.startswith("password") for k in (payload.get("user") or {})))
    check("  报告仍在使用初始口令（界面据此提示）",
          payload.get("usingDefaultPassword") is True,
          str(payload.get("usingDefaultPassword")))

    status, own = api(
        "GET", "/api/records?status=draft,pending_review,rejected,confirmed&limit=1")
    check("我的记录四状态查询可用", status == 200 and own.get("total") == 0,
          f"status={status}, total={own.get('total')}")

    section("⑧ 人员管理接口（FR-PER-01）")
    reset_cookies()
    status, _ = api("GET", "/api/users")
    check("未登录 GET /api/users → 401", status == 401, f"status={status}")

    reset_cookies()
    api("POST", "/api/login", {"loginName": "operator", "password": DEFAULT_PASSWORD})
    status, _ = api("GET", "/api/users")
    check("校验人员 GET /api/users → 403", status == 403, f"status={status}")
    status, _ = api("GET", "/api/tasks")
    check("校验人员 GET /api/tasks → 403", status == 403, f"status={status}")

    reset_cookies()
    api("POST", "/api/login", {"loginName": "admin", "password": DEFAULT_PASSWORD})
    status, payload = api("GET", "/api/users")
    check("管理员 GET /api/users → 200", status == 200, f"status={status}")
    users = payload.get("users") or []
    check("  返回四个内置账户", len(users) == 4, f"{len(users)} 个")
    check("  返回体不含密码字段",
          all(not any(k.startswith("password") for k in u) for u in users))
    check("  带回角色矩阵", len(payload.get("matrix") or []) == 3,
          f"{len(payload.get('matrix') or [])} 行")
    status, payload = api("GET", "/api/tasks?page=1&page_size=5")
    check("管理员 GET /api/tasks → 200", status == 200, f"status={status}")
    check("  返回分页结构", all(k in payload for k in ("items", "page", "page_size", "total")))

    status, payload = api("POST", "/api/users", {
        "loginName": "httptest", "displayName": "接口测试",
        "role": "operator", "password": "Zz2026xxxx",
    })
    check("管理员新增账户 → 201", status == 201, f"status={status}")
    check("  新账户角色正确",
          (payload.get("user") or {}).get("role") == "operator")
    status, payload = api("POST", "/api/users", {
        "loginName": "httptest", "displayName": "重复",
        "role": "operator", "password": "Zz2026xxxx",
    })
    check("重复登录名 → 409", status == 409, f"status={status}")

    section("⑨ 权限门仍在：造一个复核人员夹具验证越权")
    # 页面删了，但**权限门本身没删** —— 造个夹具确认它仍然拦得住。
    import hashlib
    import os as _os
    import sqlite3
    _salt = _os.urandom(16)
    _digest = hashlib.pbkdf2_hmac("sha256", b"Test2026bb", _salt, 200_000)
    _conn = sqlite3.connect(str(TEMP / "balance.db"))
    try:
        _conn.execute(
            "INSERT INTO user_account (id, login_name, display_name, role, status, "
            "password_hash, password_salt, password_algo, password_iter, created_at) "
            "VALUES ('fixture-reviewer', 't-reviewer', '测试复核员', 'reviewer', "
            "'active', ?, ?, 'pbkdf2_sha256', 200000, "
            "'2026-10-14T00:00:00.000+08:00')",
            (_digest.hex(), _salt.hex()))
        _conn.commit()
    finally:
        _conn.close()

    reset_cookies()
    status, payload = api("POST", "/api/login",
                          {"loginName": "t-reviewer", "password": "Test2026bb"})
    check("夹具复核人员登录成功", status == 200, f"status={status}")
    check("  默认入口 = 待复核记录",
          payload.get("landing") == "#/review/pending", str(payload.get("landing")))

    status, payload = api("GET", "/api/session")
    items = [i for g in (payload.get("menu") or []) for i in g["items"]]
    check("  目录仍是 13 项（不裁剪）", len(items) == 13, f"{len(items)} 项")
    check("  复核人员可用 6 项", sum(1 for i in items if i["enabled"]) == 6)
    check("  新建校验被置灰",
          next(i for i in items if i["key"] == "workbench.new")["enabled"] is False)

    status, payload = api("GET", "/api/tasks?page=1&page_size=5")
    check("复核人员 GET /api/tasks → 200", status == 200, f"status={status}")

    status, payload = api("POST", "/api/run", {"video": "x.mp4"})
    check("复核人员不能跑识别 → 403", status == 403, f"status={status}")
    check("  提示里说明了角色", "复核确认人员" in (payload.get("message") or ""),
          payload.get("message"))
    section("⑩ 越权已留痕")
    reset_cookies()
    api("POST", "/api/login", {"loginName": "operator", "password": DEFAULT_PASSWORD})
    status, session_payload = api("GET", "/api/session")
    check("校验人员会话有效", session_payload.get("authenticated") is True)

    import sqlite3
    conn = sqlite3.connect(str(TEMP / "balance.db"))
    conn.row_factory = sqlite3.Row
    denied = conn.execute(
        "SELECT actor_login, target_id FROM audit_log WHERE action='access_denied' "
        "ORDER BY occurred_at").fetchall()
    check("审计里有越权记录", len(denied) >= 1, f"{len(denied)} 条")
    check("  记下了是谁、调了什么",
          any(r["actor_login"] == "t-reviewer" and r["target_id"] == "POST /api/run"
              for r in denied),
          str([dict(r) for r in denied]))
    logins = conn.execute(
        "SELECT result, COUNT(*) AS n FROM audit_log WHERE action='login' "
        "GROUP BY result").fetchall()
    by_result = {r["result"]: r["n"] for r in logins}
    check("登录成功有留痕", by_result.get("success", 0) >= 2, str(by_result))
    check("登录失败有留痕", by_result.get("failed", 0) >= 1, str(by_result))
    conn.close()

    section("⑪ 退出登录清 Cookie")
    reset_cookies()
    api("POST", "/api/login", {"loginName": "operator", "password": DEFAULT_PASSWORD})
    check("登录后有 Cookie", len(jar) == 1, f"{len(jar)} 个")
    api("POST", "/api/logout")
    status, payload = api("GET", "/api/session")
    check("退出后 authenticated=false", payload.get("authenticated") is False)

    section("⑫ 静态页面正常提供")

    def header(headers: dict, name: str) -> str:
        """标准库发的是 Content-type（小写 t），这里按大小写不敏感取。"""
        for key, value in headers.items():
            if key.lower() == name.lower():
                return value
        return ""

    status, html, headers = raw_get("/")
    check("GET / → 200", status == 200, f"status={status}")
    check("  Content-Type 带 utf-8", "utf-8" in header(headers, "Content-Type"),
          header(headers, "Content-Type"))
    check("  是 HTML", "<html" in html.lower() or "<!doctype" in html.lower())

    for path, needle, label in (
        ("/login.html", "<form", "登录页"),
        ("/login.js", "api/session", "登录脚本"),
        ("/login.js", "renderQuickAccounts", "登录快捷账号脚本"),
        ("/login.css", ".auth-card", "登录样式"),
        ("/login.css", ".quick-account", "登录快捷账号样式"),
        ("/style.css", ".nav-item", "主样式"),
        ("/app.js", "api/session", "主脚本"),
        ("/pages/common.js", "modal", "页面公共组件"),
        ("/pages/workbench-overview.js", "workbench.overview", "工作台概览页"),
        ("/pages/workbench-mine.js", "workbench.mine", "我的记录页"),
        ("/pages/admin-users.js", "config.users", "人员与权限页"),
        ("/pages/admin-audit.js", "config.audit", "审计日志页"),
        ("/pages/admin-backup.js", "config.backup", "备份与恢复页"),
        ("/pages/config-balance.js", "config.balance", "天平清单页"),
        ("/pages/config-tasks.js", "config.tasks", "任务队列页"),
        ("/pages/review-common.js", "Review", "复核公共组件"),
        ("/pages/review-pending.js", "review.pending", "待复核记录页"),
        ("/pages/review-corrections.js", "review.corrections", "更正审批页"),
        ("/pages/review-all.js", "review.all", "全部记录页"),
        ("/pages/review-detail.js", "review.record", "记录详情页"),
        ("/pages/review-trend.js", "review.trend", "历史趋势页"),
        ("/favicon.svg", "<svg", "图标"),
    ):
        status, text, headers = raw_get(path)
        ok = status == 200 and needle in text and "utf-8" in header(headers, "Content-Type")
        check(f"GET {path} → 200 且含预期内容（{label}）", ok,
              f"status={status} ctype={header(headers, 'Content-Type')}")

    section("⑫-b 页面结构：视图容器与占位页都在")

    status, html, _ = raw_get("/")
    for needle, label in (
        ('id="view-new"', '新建校验视图容器'),
        ('id="view-placeholder"', '占位视图'),
        ('id="crumb-current"', '面包屑当前项'),
        ('id="user-role"', '顶栏角色'),
        ('id="btn-logout"', '退出登录按钮'),
        ('id="default-pwd-warning"', '初始口令提示条'),
    ):
        check(f"index.html 含 {label}", needle in html, needle)

    # ★ 管理员三页已经实现：容器与承载脚本都必须在页面里。
    for needle, label in (
        ('id="view-overview"', '工作台概览视图容器'),
        ('id="view-mine"', '我的记录视图容器'),
        ('id="view-users"', '人员与权限视图容器'),
        ('id="view-audit"', '审计日志视图容器'),
        ('id="view-backup"', '备份与恢复视图容器'),
        ('id="view-balance"', '天平清单视图容器'),
        ('id="view-tasks"', '任务队列视图容器'),
        ('id="view-pending"', '待复核记录视图容器'),
        ('id="view-corrections"', '更正审批视图容器'),
        ('id="view-records"', '全部记录视图容器'),
        ('id="view-trend"', '历史趋势视图容器'),
        ('id="view-record-detail"', '记录详情视图容器'),
        ('id="toast-stack"', '浮动提示容器'),
        ('src="pages/workbench-overview.js"', '工作台概览脚本'),
        ('src="pages/workbench-mine.js"', '我的记录脚本'),
    ):
        check(f"index.html 含 {label}", needle in html, needle)

    status, lhtml, _ = raw_get("/login.html")
    for needle, label in (
        ('id="setup-password-hint"', '口令规则提示位'),
        ('id="pane-blocked"', '「需先初始化」面板'),
        ('id="quick-login"', '本机测试账号快捷区'),
        ('id="quick-list"', '测试账号列表'),
    ):
        check(f"login.html 含 {label}", needle in lhtml, needle)

    section("⑫-c 口令规则由服务端下发（前端不重复实现）")

    status, payload = api("GET", "/api/setup/status")
    check("/api/setup/status 带回 passwordRule",
          bool(payload.get("passwordRule")), str(payload.get("passwordRule")))

    section("⑬ 未知接口")
    status, payload = api("GET", "/api/nonexistent")
    check("未知 API → 404", status == 404, f"status={status}")
    status, payload = api("GET", "/api/users/abc/def/ghi")
    check("路径太长的 → 404（不误匹配）", status == 404, f"status={status}")

finally:
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    if logfile is not None:
        logfile.close()

# 服务端日志里的异常要报出来
log_path = TEMP / "server.log"
if log_path.is_file():
    log_text = log_path.read_text(encoding="utf-8", errors="replace")
    section("⑭ 服务端日志无异常")
    check("日志里没有 Traceback", "Traceback" not in log_text,
          log_text[-300:] if "Traceback" in log_text else "")

shutil.rmtree(TEMP, ignore_errors=True)

print("\n" + "=" * 76)
print(f"通过 {passed} 项，失败 {failed} 项")
print("=" * 76)
raise SystemExit(1 if failed else 0)
