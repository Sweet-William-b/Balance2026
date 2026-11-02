"""内置初始账户的回归验证。

    ..\\.venv\\Scripts\\python.exe -X utf8 tests\\verify_p1_seed.py

覆盖：内置账户、幂等、不被"复活"、初始口令提示、审计日志不可删。
全程使用临时数据库，跑完自动清理。
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from api import routes as api_routes                       # noqa: E402
from api.request import Request                            # noqa: E402
from db import DatabaseError, bootstrap, connect           # noqa: E402
from models import accounts as accounts_model              # noqa: E402
from services import accounts as accounts_service          # noqa: E402
from services import auth, security                        # noqa: E402
from services.errors import ConflictError, ForbiddenError         # noqa: E402

TEMP = APP / ".cache" / "seedtest"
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


def call(method: str, path: str, *, body=None, actor=None, token=None,
         is_local=True) -> tuple[int, dict]:
    if actor is None and token:
        resolved = auth.resolve(db, token)
        if resolved is not None:
            actor = resolved["user"]
    request = Request(db=db, method=method, path=path, query={}, body=body or {},
                      token=token, client_ip="127.0.0.1", user_agent="verify-seed",
                      is_local=is_local, actor=actor)
    return api_routes.dispatch(request)


# --------------------------------------------------------------------------- #
if TEMP.exists():
    shutil.rmtree(TEMP)
TEMP.mkdir(parents=True)

section("① 全新数据库：内置账户")
db = connect(DB_PATH)
bootstrap(db)

check("建库后还没有账户", accounts_model.count_users(db) == 0)
check("此时需要初始化", auth.setup_required(db))

created = accounts_service.seed_initial_accounts(db)
check("创建了内置账户", created == [name for name, _, _ in security.SEED_ACCOUNTS],
      str(created))
check("账户数与清单一致",
      accounts_model.count_users(db) == len(security.SEED_ACCOUNTS),
      f"{accounts_model.count_users(db)} 个")
check("不再需要初始化", not auth.setup_required(db))

users = {u["login_name"]: u for u in accounts_model.list_users(db)}
for login_name, display_name, role in security.SEED_ACCOUNTS:
    user = users.get(login_name)
    check(f"  账户 {login_name} 存在且角色是 {role}",
          user is not None and user["role"] == role,
          f"{user and user['display_name']} / {user and user['status']}")
    check(f"  姓名是「{display_name}」",
          user is not None and user["display_name"] == display_name)
    check(f"  是在用状态", user is not None and user["status"] == "active")

section("② 三类角色都已内置")
# ★ 管理员页与复核页已经做出来，所以三个角色各内置一个账户。
seeded_roles = {role for _, _, role in security.SEED_ACCOUNTS}
check("内置清单覆盖三个角色", seeded_roles == set(security.ROLE_ORDER),
      str(sorted(seeded_roles)))
check("库里确有 admin", accounts_model.find_by_login(db, "admin") is not None)
check("库里确有 reviewer", accounts_model.find_by_login(db, "reviewer") is not None)
check("角色定义仍然合法",
      security.is_valid_role("admin") and security.is_valid_role("reviewer"))
check("三组菜单结构仍在",
      [g["key"] for g in security.MENU_GROUPS] == ["workbench", "review", "config"])

section("③ 内置账户能用初始口令登录")
for login_name, _, role in security.SEED_ACCOUNTS:
    status, payload = call("POST", "/api/login",
                           body={"loginName": login_name,
                                 "password": security.DEFAULT_PASSWORD})
    check(f"{login_name} 能登录", status == 200, f"status={status}")
    check(f"  角色正确（{role}）", payload.get("user", {}).get("role") == role)
    check(f"  默认入口是 {security.landing_route(role)}",
          payload.get("landing") == security.landing_route(role),
          str(payload.get("landing")))

section("④ 初始口令必须自身符合口令规则")
check("长度够", len(security.DEFAULT_PASSWORD) >= security.MIN_PASSWORD_LENGTH,
      f"{len(security.DEFAULT_PASSWORD)} 位")
check("符合全部规则",
      security.password_problems(security.DEFAULT_PASSWORD) == [],
      str(security.password_problems(security.DEFAULT_PASSWORD)))
check("与任何登录名都不同",
      all(security.DEFAULT_PASSWORD.lower() != ln.lower()
          for ln, _, _ in security.SEED_ACCOUNTS))

section("⑤ 初始口令提示（不强制修改，但必须一直可见）")
_, payload = call("POST", "/api/login",
                  body={"loginName": security.SEED_ACCOUNTS[0][0],
                        "password": security.DEFAULT_PASSWORD})
token = payload["token"]
status, session = call("GET", "/api/session", token=token)
check("/api/session 报告正在使用初始口令",
      session.get("usingDefaultPassword") is True,
      str(session.get("usingDefaultPassword")))
check("服务层判断一致",
      accounts_service.is_using_default_password(db, session["user"]) is True)

status, _ = call("POST", "/api/me/password", actor=session["user"],
                 body={"currentPassword": security.DEFAULT_PASSWORD,
                       "newPassword": "MyOwn2026x"})
check("改密码成功", status == 200, f"status={status}")

_, payload2 = call("POST", "/api/login", body={"loginName": security.SEED_ACCOUNTS[0][0],
                                              "password": "MyOwn2026x"})
check("改密后能用新密码登录", bool(payload2.get("token")))
status, session2 = call("GET", "/api/session", token=payload2["token"])
check("改密后不再报告使用初始口令",
      session2.get("usingDefaultPassword") is False,
      str(session2.get("usingDefaultPassword")))

# 改回初始口令，方便后面继续测
accounts_model.set_password(db, users[security.SEED_ACCOUNTS[0][0]]["id"],
                            **security.hash_password(security.DEFAULT_PASSWORD))

section("⑥ 幂等：重复调用不会重复创建")
again = accounts_service.seed_initial_accounts(db)
check("第二次调用不创建任何账户", again == [], str(again))
check("账户数不变", accounts_model.count_users(db) == len(security.SEED_ACCOUNTS))

section("⑦ 不会把管理员停用/改名的账户「复活」")
first_login = security.SEED_ACCOUNTS[0][0]
accounts_model.set_status(db, users[first_login]["id"], active=False)
accounts_model.update_profile(db, users[first_login]["id"], display_name="改过的名字")
accounts_service.seed_initial_accounts(db)

row = accounts_model.find_by_id(db, users[first_login]["id"])
check("被停用的账户仍然是停用", row["status"] == "disabled", row["status"])
check("被改名的账户姓名没被改回去", row["display_name"] == "改过的名字",
      row["display_name"])
check("账户数没变（没被补建新的）",
      accounts_model.count_users(db) == len(security.SEED_ACCOUNTS))

section("⑧ 审计日志删不掉（触发器真的在挡）")
# 想清空审计日志会被触发器拦下 —— 把它变成正式断言。
try:
    db.execute("DELETE FROM audit_log")
    check("DELETE FROM audit_log 被拒绝", False, "竟然删成功了")
except DatabaseError as exc:
    check("DELETE FROM audit_log 被拒绝", "只允许追加" in str(exc), str(exc)[:56])

try:
    db.execute("UPDATE audit_log SET action = 'login'")
    check("UPDATE audit_log 被拒绝", False, "竟然改成功了")
except DatabaseError as exc:
    check("UPDATE audit_log 被拒绝", "只允许追加" in str(exc), str(exc)[:56])

check("所以删账户不会带走审计留痕",
      db.scalar("SELECT COUNT(*) AS n FROM audit_log") > 0,
      f"仍有 {db.scalar('SELECT COUNT(*) AS n FROM audit_log')} 条")

section("⑨ 账户被清空时会自动恢复")
db.execute("DELETE FROM session")
db.execute("DELETE FROM verification_version")
db.execute("UPDATE user_account SET created_by = NULL, updated_by = NULL, "
           "disabled_by = NULL")
for u in accounts_model.list_users(db):
    db.execute("DELETE FROM user_account WHERE id = ?", (u["id"],))
check("已清空", accounts_model.count_users(db) == 0)
check("此时又需要初始化", auth.setup_required(db))

restored = accounts_service.seed_initial_accounts(db)
check("自动恢复出内置账户",
      restored == [name for name, _, _ in security.SEED_ACCOUNTS], str(restored))
check("恢复后仍能登录",
      call("POST", "/api/login",
           body={"loginName": first_login,
                 "password": security.DEFAULT_PASSWORD})[0] == 200)

section("⑩ 初始化向导仍然可用（兜底）")
check("seed 之后 setup_required 为假", not auth.setup_required(db))
try:
    call("POST", "/api/setup", body={"loginName": "x", "displayName": "y",
                                    "password": "Zz2026xx"})
    check("已有账户时不允许再走初始化", False, "竟然成功了")
except ConflictError as exc:
    check("已有账户时不允许再走初始化", True, str(exc)[:40])

section("⑪ 人员管理接口已恢复（FR-PER-01）")
from api.routes import find_route  # noqa: E402

check("/api/users 已在路由表里", find_route("GET", "/api/users") is not None)
check("/api/users/{id} 也在", find_route("PATCH", "/api/users/abc") is not None)
check("密码重置接口也在",
      find_route("POST", "/api/users/abc/password") is not None)

# 第 ⑨ 节清空并重建过账户，所以这里重新取一次 id
admin_row = accounts_model.find_by_login(db, "admin")
check("重建后的 admin 账户存在且在用",
      admin_row is not None and admin_row["status"] == "active")
_, admin_login = call("POST", "/api/login",
                      body={"loginName": "admin",
                            "password": security.DEFAULT_PASSWORD})
admin_token = admin_login.get("token")
status, payload = call("GET", "/api/users", token=admin_token)
check("管理员能取账户列表", status == 200, f"status={status}")
check("  列表里带三个内置账户",
      {u["login_name"] for u in payload.get("users", [])}
      >= {name for name, _, _ in security.SEED_ACCOUNTS},
      str([u["login_name"] for u in payload.get("users", [])]))
check("  返回体不含密码字段",
      all(not any(k.startswith("password") for k in u)
          for u in payload.get("users", [])))

_, operator_login = call("POST", "/api/login",
                         body={"loginName": "operator",
                               "password": security.DEFAULT_PASSWORD})
try:
    call("GET", "/api/users", token=operator_login.get("token"))
    check("校验人员不能取账户列表（403）", False, "竟然成功了")
except ForbiddenError as exc:
    check("校验人员不能取账户列表（403）", True, str(exc)[:40])

# --------------------------------------------------------------------------- #
db.close()
db = None
shutil.rmtree(TEMP, ignore_errors=True)

print("\n" + "=" * 76)
print(f"通过 {passed} 项，失败 {failed} 项")
print("=" * 76)
raise SystemExit(1 if failed else 0)
