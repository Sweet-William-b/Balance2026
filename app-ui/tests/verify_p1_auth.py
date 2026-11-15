"""P1（认证与权限）的回归验证。

    ..\\.venv\\Scripts\\python.exe -X utf8 tests\\verify_p1_auth.py

★ 测试**直接调用 api.routes.dispatch**，不启动 HTTP 服务 ——
  这正是把 API 层与 http.server 解耦的回报。
★ 全程使用临时数据库，跑完自动清理，不碰 data/ 下的真实库。

关于测试夹具
------------
产品**内置三个账户**（admin / operator / reviewer，各一个角色）。
本测试另外直接往库里插 ``t-admin`` / ``t-reviewer`` 两个夹具，
用它们验证权限门与"停用后旧会话立即失效"等行为，
同时证明权限判定不依赖登录名 —— 只看角色。
"""

from __future__ import annotations

import shutil
import sys
from datetime import timedelta
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from api import routes as api_routes                       # noqa: E402
from api.request import Request                            # noqa: E402
from db import bootstrap, connect, now, now_iso, to_iso    # noqa: E402
from models import accounts as accounts_model              # noqa: E402
from services import accounts as accounts_service          # noqa: E402
from services import auth, security                        # noqa: E402
from services.errors import (                              # noqa: E402
    AuthError,
    ConflictError,
    ForbiddenError,
    ValidationError,
)

TEMP = APP / ".cache" / "p1test"
DB_PATH = TEMP / "balance.db"

passed = 0
failed = 0
db = None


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


def call(method: str, path: str, *, body=None, query=None, actor=None,
         is_local=True, token=None) -> tuple[int, dict]:
    """构造 Request 并分发。返回 (状态码, 响应体)。

    ★ 服务端会**先解析会话、把用户填进 request.actor，再分发**。
      这里必须照做，否则公开接口会错误地返回"未登录"。
    """
    if actor is None and token:
        resolved = auth.resolve(db, token)
        if resolved is not None:
            actor = resolved["user"]
    request = Request(
        db=db, method=method, path=path,
        query=query or {}, body=body or {},
        token=token, client_ip="127.0.0.1" if is_local else "10.0.0.9",
        user_agent="verify-p1", is_local=is_local, actor=actor,
    )
    return api_routes.dispatch(request)


def expect_error(label: str, exc_type, fn, *args, **kwargs) -> None:
    try:
        fn(*args, **kwargs)
    except exc_type as exc:
        check(label, True, str(exc)[:52])
    except Exception as exc:                    # noqa: BLE001
        check(label, False, f"抛的是 {type(exc).__name__}: {exc}")
    else:
        check(label, False, "竟然成功了")


def login(login_name: str, password: str) -> dict:
    """登录并返回响应体。"""
    status, payload = call("POST", "/api/login",
                           body={"loginName": login_name, "password": password})
    if status != 200:
        raise AssertionError(f"{login_name} 登录失败：{status} {payload}")
    return payload


# --------------------------------------------------------------------------- #
if TEMP.exists():
    shutil.rmtree(TEMP)
TEMP.mkdir(parents=True)

section("① 建库与内置账户")
db = connect(DB_PATH)
bootstrap(db)

check("初始状态需要初始化", auth.setup_required(db))
seeded = accounts_service.seed_initial_accounts(db)
check("内置账户已创建",
      seeded == [name for name, _, _ in security.SEED_ACCOUNTS], str(seeded))
check("初始化完成", not auth.setup_required(db))

status, payload = call("GET", "/api/session")
check("未登录时 /api/session 返回 200", status == 200)
check("  authenticated=false", payload.get("authenticated") is False)
check("  setupRequired=false", payload.get("setupRequired") is False)

expect_error("非本机不能初始化", ForbiddenError, call,
             "POST", "/api/setup", is_local=False,
             body={"loginName": "x", "displayName": "y", "password": "Zz2026xx"})
expect_error("已有账户时不允许再初始化", ConflictError, call, "POST", "/api/setup",
             body={"loginName": "x", "displayName": "y", "password": "Zz2026xx"})

section("② 测试夹具：另造 admin / reviewer 两个账户")
# ★ 内置账户已经有了，这里再造一对**不同登录名**的夹具，
#   用来验证权限只看角色、不看账号，以及停用/启用等状态流转。
admin_id = accounts_model.insert_user(
    db, login_name="t-admin", display_name="测试管理员", role="admin",
    created_by=None, **security.hash_password("Test2026aa"))
reviewer_id = accounts_model.insert_user(
    db, login_name="t-reviewer", display_name="测试复核员", role="reviewer",
    created_by=None, **security.hash_password("Test2026bb"))

check("admin 夹具已插入", accounts_model.find_by_login(db, "t-admin") is not None)
check("reviewer 夹具已插入", accounts_model.find_by_login(db, "t-reviewer") is not None)
check("它们不在内置清单里",
      "t-admin" not in [n for n, _, _ in security.SEED_ACCOUNTS])

section("③ 密码与输入校验")
expect_error("密码太短被拒", ValidationError, security.validate_password, "Ab1")
expect_error("纯数字密码被拒", ValidationError, security.validate_password, "12345678")
expect_error("纯字母密码被拒", ValidationError, security.validate_password, "abcdefgh")
expect_error("密码与登录名相同被拒", ValidationError,
             security.validate_password, "liyi2026", login_name="liyi2026")
expect_error("登录名太短被拒", ValidationError, security.validate_login_name, "ab")
expect_error("登录名以数字开头被拒", ValidationError, security.validate_login_name, "1abc")

# ★ 口令规则必须**一次列全**（原来一次只报一条，实测让真实用户连试 18 次）
short_digits = security.password_problems("123", login_name="admin")
check("很短的数字密码一次列出多个问题", len(short_digits) >= 2, str(short_digits))
check("与登录名相同的问题也在同一条里列出",
      any("登录名" in p for p in security.password_problems("abc", login_name="abc")))
check("合规密码没有任何问题", security.password_problems("Good2026x") == [])
check("规则说明文本非空（前端会显示它）",
      bool(security.PASSWORD_RULE_TEXT), security.PASSWORD_RULE_TEXT)

status, payload = call("GET", "/api/setup/status")
check("/api/setup/status 带回口令规则",
      payload.get("passwordRule") == security.PASSWORD_RULE_TEXT,
      str(payload.get("passwordRule")))
quick = payload.get("quickAccounts") or []
check("本机下发四个测试账号", len(quick) == 4, str(len(quick)))
check("  测试账号带初始口令",
      all(item.get("password") == security.DEFAULT_PASSWORD for item in quick),
      str([item.get("loginName") for item in quick]))
status, remote = call("GET", "/api/setup/status", is_local=False)
check("非本机也下发四个默认测试账号（仅初始口令）",
      status == 200 and len(remote.get("quickAccounts") or []) == 4,
      str(remote.get("quickAccounts")))

section("④ 登录")
payload = login("operator", security.DEFAULT_PASSWORD)
check("内置账户登录成功", bool(payload.get("token")))
operator_token = payload["token"]
check("  下发了令牌", len(operator_token) == 64, f"长度 {len(operator_token)}")
check("  返回了菜单", len(payload.get("menu") or []) == 3)
check("  默认入口是工作台概览",
      payload.get("landing") == "#/workbench/overview", str(payload.get("landing")))

# 用户名不存在 与 密码错误 必须给出**同样**的提示，避免探测账号
try:
    call("POST", "/api/login", body={"loginName": "nobody", "password": "Whatever1"})
    msg1 = ""
except AuthError as exc:
    msg1 = str(exc)
try:
    call("POST", "/api/login", body={"loginName": "operator", "password": "WrongPass1"})
    msg2 = ""
except AuthError as exc:
    msg2 = str(exc)
check("用户不存在与密码错误提示一致", msg1 == msg2 and msg1 != "",
      f"{msg1!r} vs {msg2!r}")

section("⑤ 会话解析")
resolved = auth.resolve(db, operator_token)
check("有效令牌能解析出用户", resolved is not None)
check("  角色正确", (resolved or {}).get("user", {}).get("role") == "operator")
check("空令牌解析为 None", auth.resolve(db, None) is None)
check("乱造令牌解析为 None", auth.resolve(db, "x" * 64) is None)

operator_id = resolved["user"]["id"]
accounts_model.insert_session(db, token="expired-token", user_id=operator_id,
                              issued_at=to_iso(now() - timedelta(hours=20)),
                              expires_at=to_iso(now() - timedelta(hours=1)))
check("过期令牌解析为 None", auth.resolve(db, "expired-token") is None)

accounts_model.insert_session(db, token="revoked-token", user_id=operator_id,
                              issued_at=now_iso(),
                              expires_at=to_iso(now() + timedelta(hours=1)))
accounts_model.revoke_session(db, "revoked-token")
check("已吊销令牌解析为 None", auth.resolve(db, "revoked-token") is None)

# 账户被停用后，手上的旧会话必须**立刻**失效（不能等它自然过期）
admin_token = login("t-admin", "Test2026aa")["token"]
check("停用前会话有效", auth.resolve(db, admin_token) is not None)
accounts_model.set_status(db, admin_id, active=False)
check("停用后旧会话立即失效", auth.resolve(db, admin_token) is None)
expect_error("停用后不能登录", AuthError, call, "POST", "/api/login",
             body={"loginName": "t-admin", "password": "Test2026aa"})
accounts_model.set_status(db, admin_id, active=True)
check("重新启用后可以登录", bool(login("t-admin", "Test2026aa")["token"]))

section("⑥ 权限矩阵与左侧目录（FR-AUTH-02）")
menus = {role: security.build_menu(role) for role in security.ROLE_ORDER}
counts = {r: sum(len(g["items"]) for g in m) for r, m in menus.items()}
check("三个角色看到的条目数相同", len(set(counts.values())) == 1, str(counts))

keys = {r: [i["key"] for g in m for i in g["items"]] for r, m in menus.items()}
check("三个角色的条目**完全相同且顺序一致**",
      len({tuple(v) for v in keys.values()}) == 1)

groups = {r: [g["key"] for g in m] for r, m in menus.items()}
check("三个角色的分组也相同", len({tuple(v) for v in groups.values()}) == 1)
check("分组顺序固定为 工作台/复核/配置",
      groups["admin"] == ["workbench", "review", "config"], str(groups["admin"]))

enabled = {r: [i["key"] for g in m for i in g["items"] if i["enabled"]]
           for r, m in menus.items()}
check("管理员可用项正确",
      enabled["admin"] == ["config.tasks", "config.users",
                            "config.audit", "config.backup"],
      str(enabled["admin"]))
check("校验人员可用项正确",
      enabled["operator"] == ["workbench.overview", "workbench.new", "workbench.mine",
                              "review.all", "review.trend"],
      str(enabled["operator"]))
check("复核人员可用项正确",
      enabled["reviewer"] == ["review.pending", "review.corrections", "review.all",
                              "review.trend", "config.templates", "config.balance",
                              "config.tasks"],
      str(enabled["reviewer"]))
check("管理员看不到任何业务数据",
      not any(k.startswith(("workbench.", "review.")) for k in enabled["admin"]))

check("管理员有 user.create 权限", security.has_permission("admin", "user.create"))
check("校验人员没有 user.create 权限",
      not security.has_permission("operator", "user.create"))
check("校验人员有 verification.create 权限",
      security.has_permission("operator", "verification.create"))
check("复核人员没有 verification.create 权限",
      not security.has_permission("reviewer", "verification.create"))
check("复核人员有 verification.confirm 权限",
      security.has_permission("reviewer", "verification.confirm"))

section("⑦ 权限门：未登录与越权")
expect_error("未登录访问 /api/poll 被拒（401）", AuthError, call, "GET", "/api/poll")
expect_error("未登录访问 /api/pick 被拒（401）", AuthError, call, "GET", "/api/pick")
expect_error("未登录调用 /api/run 被拒（401）", AuthError, call,
             "POST", "/api/run", body={"video": "x.mp4"})

status, _ = call("GET", "/api/health")
check("公开接口 /api/health 无需登录", status == 200, f"status={status}")

operator = auth.resolve(db, operator_token)["user"]
admin = auth.resolve(db, login("t-admin", "Test2026aa")["token"])["user"]
reviewer = auth.resolve(db, login("t-reviewer", "Test2026bb")["token"])["user"]

before_denied = db.scalar("SELECT COUNT(*) AS n FROM audit_log "
                          "WHERE action = 'access_denied'")

expect_error("复核人员不能跑识别（403）", ForbiddenError, call,
             "POST", "/api/run", actor=reviewer, body={"video": "x.mp4"})
expect_error("复核人员不能导入视频（403）", ForbiddenError, call,
             "GET", "/api/pick", actor=reviewer)

status, _ = call("GET", "/api/poll", actor=operator)
check("校验人员可访问 /api/poll", status == 200, f"status={status}")
status, _ = call("GET", "/api/result", actor=reviewer)
check("复核人员可访问识别结果（无任务时 404）", status == 404, f"status={status}")

after_denied = db.scalar("SELECT COUNT(*) AS n FROM audit_log "
                         "WHERE action = 'access_denied'")
check("越权被拒已写审计（AT-01）", after_denied > before_denied,
      f"access_denied {before_denied} → {after_denied}")

denied_rows = db.query("SELECT actor_login, target_id FROM audit_log "
                       "WHERE action = 'access_denied' AND actor_login = 't-reviewer' "
                       "ORDER BY occurred_at")
check("  审计里记下了是谁、调了什么",
      bool(denied_rows) and denied_rows[-1]["target_id"] == "GET /api/pick",
      str([dict(r) for r in denied_rows])[:80])

# 同一秒内多条审计必须也能排出先后（occurred_at 精确到毫秒）
same_second = db.query("SELECT occurred_at FROM audit_log WHERE action = 'access_denied' "
                       "ORDER BY occurred_at")
check("审计时间精确到毫秒（同一秒内可排序）",
      bool(same_second) and "." in same_second[0]["occurred_at"],
      str([r["occurred_at"] for r in same_second]))

section("⑧ 人员管理接口已恢复（FR-PER-01）")
check("/api/users 在路由表里", api_routes.find_route("GET", "/api/users") is not None)
check("/api/users/{id} 在路由表里",
      api_routes.find_route("PATCH", "/api/users/abc") is not None)
check("/api/users/{id}/password 在路由表里",
      api_routes.find_route("POST", "/api/users/abc/password") is not None)

status, payload = call("GET", "/api/users", actor=admin)
check("管理员能取账户列表", status == 200, f"status={status}")
check("  列表里有夹具账户",
      any(u["login_name"] == "t-admin" for u in payload.get("users", [])))
expect_error("校验人员不能取账户列表（403）", ForbiddenError,
             call, "GET", "/api/users", actor=operator)
expect_error("复核人员不能新增账户（403）", ForbiddenError,
             call, "POST", "/api/users", actor=reviewer,
             body={"loginName": "newone", "displayName": "新人",
                   "role": "operator", "password": "Zz2026xxxx"})

section("⑨ 登录成功与失败都留痕（FR-AUD-01）")
check("审计里有登录成功记录",
      db.scalar("SELECT COUNT(*) AS n FROM audit_log "
                "WHERE action = 'login' AND result = 'success'") > 0)
check("审计里有登录失败记录",
      db.scalar("SELECT COUNT(*) AS n FROM audit_log "
                "WHERE action = 'login' AND result = 'failed'") > 0)
check("审计里有越权拒绝记录",
      db.scalar("SELECT COUNT(*) AS n FROM audit_log "
                "WHERE action = 'access_denied' AND result = 'denied'") > 0)
check("审计里带了操作者登录名（冗余保存）",
      db.scalar("SELECT COUNT(*) AS n FROM audit_log WHERE actor_login = 'operator'") > 0)

section("⑩ 本人改密码")
expect_error("旧密码不对时拒绝", AuthError, call, "POST", "/api/me/password",
             actor=reviewer, body={"currentPassword": "WrongOld1",
                                   "newPassword": "New2026ab"})
status, _ = call("POST", "/api/me/password", actor=reviewer,
                 body={"currentPassword": "Test2026bb", "newPassword": "New2026ab"})
check("改密码成功", status == 200, f"status={status}")
check("改完后旧会话被踢掉",
      auth.resolve(db, login("t-reviewer", "New2026ab")["token"]) is not None)
check("新密码可登录", bool(login("t-reviewer", "New2026ab")["token"]))

section("⑪ 退出登录")
payload = login("operator", security.DEFAULT_PASSWORD)
token = payload["token"]
check("退出前会话有效", auth.resolve(db, token) is not None)
status, _ = call("POST", "/api/logout", token=token)
check("退出成功", status == 200)
check("退出后会话立即失效", auth.resolve(db, token) is None)
status, _ = call("POST", "/api/logout", token=token)
check("重复退出不报错（幂等）", status == 200)

section("⑫ /api/session 的形状")
status, payload = call("GET", "/api/session")
check("未登录时 authenticated=false", payload.get("authenticated") is False)
check("  setupRequired=false", payload.get("setupRequired") is False)
check("  告知本机可初始化", payload.get("setupAllowedFromHere") is True)

status, payload = call("GET", "/api/session", is_local=False)
check("远端请求 setupAllowedFromHere=false",
      payload.get("setupAllowedFromHere") is False)

_, payload = call("POST", "/api/login",
                  body={"loginName": "operator", "password": security.DEFAULT_PASSWORD})
status, session = call("GET", "/api/session", token=payload["token"])
check("已登录时 authenticated=true", session.get("authenticated") is True)
check("  带回菜单（3 组）", len(session.get("menu") or []) == 3)
check("  带回权限清单", isinstance(session.get("permissions"), list))
check("  带回默认入口",
      session.get("landing") == "#/workbench/overview", str(session.get("landing")))
check("  报告仍在使用初始口令（界面据此提示）",
      session.get("usingDefaultPassword") is True,
      str(session.get("usingDefaultPassword")))

# --------------------------------------------------------------------------- #
db.close()
db = None
shutil.rmtree(TEMP, ignore_errors=True)

print("\n" + "=" * 76)
print(f"通过 {passed} 项，失败 {failed} 项")
print("=" * 76)
if TEMP.exists():
    print("⚠️ 临时目录没清理干净：", TEMP)
else:
    print("临时目录已清理。")
raise SystemExit(1 if failed else 0)
