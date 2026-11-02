"""P1（人员与权限 / 审计查询 / 备份）的回归验证。

    ..\\.venv\\Scripts\\python.exe -X utf8 tests\\verify_p1_admin.py

覆盖：
  - 人员列表与越权（管理员 / 校验人员 / 复核人员）
  - 新增、改名、改角色、停用、启用、重置口令
  - 业务护栏：不能停用自己、不能把最后一个管理员停用或降级
  - 停用/重置后旧会话立即失效
  - 审计查询接口（筛选、分页、字典）
  - 备份接口（在线备份、审计留痕、备份文件是完整库）

★ 全程临时数据库，跑完自动清理，不碰 data/ 下的真实库。
"""

from __future__ import annotations

import shutil
import sqlite3
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from api import routes as api_routes                       # noqa: E402
from api.request import Request                            # noqa: E402
from db import backup_dir_for, bootstrap, connect          # noqa: E402
from models import accounts as accounts_model              # noqa: E402
from services import accounts as accounts_service          # noqa: E402
from services import auth, security                        # noqa: E402
from services.errors import (                              # noqa: E402
    AuthError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)

TEMP = APP / ".cache" / "admintest"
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
         token=None, is_local=True) -> tuple[int, dict]:
    if actor is None and token:
        resolved = auth.resolve(db, token)
        if resolved is not None:
            actor = resolved["user"]
    request = Request(
        db=db, method=method, path=path,
        query=query or {}, body=body or {},
        token=token, client_ip="127.0.0.1" if is_local else "10.0.0.9",
        user_agent="verify-admin", is_local=is_local, actor=actor,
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


def login(login_name: str, password: str = security.DEFAULT_PASSWORD) -> tuple[str, dict]:
    status, payload = call("POST", "/api/login",
                           body={"loginName": login_name, "password": password})
    if status != 200:
        raise AssertionError(f"{login_name} 登录失败：{status} {payload}")
    return payload["token"], auth.resolve(db, payload["token"])["user"]


# --------------------------------------------------------------------------- #
if TEMP.exists():
    shutil.rmtree(TEMP)
TEMP.mkdir(parents=True)

db = connect(DB_PATH)
bootstrap(db)
accounts_service.seed_initial_accounts(db)

admin_token, admin = login("admin")
operator_token, operator = login("operator")
reviewer_token, reviewer = login("reviewer")

section("① 账户列表与越权")
status, payload = call("GET", "/api/users", actor=admin)
check("管理员能取账户列表", status == 200, f"status={status}")
users = {u["login_name"]: u for u in payload.get("users", [])}
check("  四个内置账户都在（含第二名检验人员）",
      set(users) == {"admin", "operator", "operator2", "reviewer"},
      str(sorted(users)))
check("  返回角色矩阵（3 行）", len(payload.get("matrix") or []) == 3,
      f"{len(payload.get('matrix') or [])} 行")
check("  返回口令规则", bool(payload.get("passwordRule")),
      str(payload.get("passwordRule")))
check("  带回当前操作者 id", (payload.get("me") or {}).get("id") == admin["id"])
check("  不含任何密码字段",
      all(not any(k.startswith("password") for k in u) for u in users.values()))
check("  角色标签已展开", users["admin"]["role_label"] == "系统管理员",
      users["admin"].get("role_label"))
check("  状态已展开为布尔值", users["admin"]["active"] is True)

expect_error("校验人员不能看账户列表（403）", ForbiddenError,
             call, "GET", "/api/users", actor=operator)
expect_error("复核人员不能看账户列表（403）", ForbiddenError,
             call, "GET", "/api/users", actor=reviewer)
expect_error("未登录不能看账户列表（401）", AuthError,
             call, "GET", "/api/users")

section("② 新增账户")
status, payload = call("POST", "/api/users", actor=admin, body={
    "loginName": "newreview", "displayName": "新复核员",
    "role": "reviewer", "password": "NewRev2026",
})
check("新增复核人员 → 201", status == 201, f"status={status}")
new_review = payload.get("user") or {}
check("  返回角色正确", new_review.get("role") == "reviewer")
check("  初始状态为启用", new_review.get("status") == "active")
check("  最近登录为空", new_review.get("last_login_at") is None)

status, _ = call("POST", "/api/users", actor=admin, body={
    "loginName": "newop", "displayName": "新校验员",
    "role": "operator", "password": "NewOpe2026",
})
check("新增校验人员 → 201", status == 201, f"status={status}")
new_op = accounts_model.find_by_login(db, "newop")

expect_error("重复登录名 → ConflictError", ConflictError,
             call, "POST", "/api/users", actor=admin, body={
                 "loginName": "newop", "displayName": "重复",
                 "role": "operator", "password": "NewOpe2026"})
expect_error("角色不合法 → ValidationError", ValidationError,
             call, "POST", "/api/users", actor=admin, body={
                 "loginName": "badrole", "displayName": "角色错",
                 "role": "superuser", "password": "NewOpe2026"})
expect_error("口令太弱 → ValidationError", ValidationError,
             call, "POST", "/api/users", actor=admin, body={
                 "loginName": "weakpwd", "displayName": "弱口令",
                 "role": "operator", "password": "12345678"})
expect_error("登录名不合法 → ValidationError", ValidationError,
             call, "POST", "/api/users", actor=admin, body={
                 "loginName": "1abc", "displayName": "登录名错",
                 "role": "operator", "password": "NewOpe2026"})

status, _ = call("POST", "/api/login",
                 body={"loginName": "newop", "password": "NewOpe2026"})
check("新账户可以直接登录", status == 200, f"status={status}")

audit_row = db.query_one(
    "SELECT * FROM audit_log WHERE action = 'config_change' "
    "AND target_id = ? ORDER BY occurred_at DESC", (new_op["id"],))
check("新增账户写了审计", audit_row is not None)
check("  审计里有创建后的值",
      audit_row is not None and "newop" in (audit_row["after_value"] or ""),
      (audit_row or {}).get("after_value"))

section("③ 修改账户")
status, payload = call("PATCH", f"/api/users/{new_op['id']}", actor=admin,
                       body={"displayName": "改过的名字"})
check("改姓名成功", status == 200, f"status={status}")
check("  姓名已更新",
      accounts_model.find_by_id(db, new_op["id"])["display_name"] == "改过的名字")

status, payload = call("PATCH", f"/api/users/{new_op['id']}", actor=admin,
                       body={"role": "reviewer"})
check("改角色成功", status == 200, f"status={status}")
check("  角色已更新",
      accounts_model.find_by_id(db, new_op["id"])["role"] == "reviewer")

change_row = db.query_one(
    "SELECT * FROM audit_log WHERE action = 'config_change' "
    "AND target_id = ? AND before_value IS NOT NULL ORDER BY occurred_at DESC",
    (new_op["id"],))
check("修改账户留了前后值", change_row is not None
      and "operator" in (change_row["before_value"] or ""),
      (change_row or {}).get("before_value"))

expect_error("不能修改自己的角色", ConflictError,
             call, "PATCH", f"/api/users/{admin['id']}", actor=admin,
             body={"role": "operator"})
expect_error("不存在的账户 → NotFoundError", NotFoundError,
             call, "PATCH", "/api/users/does-not-exist", actor=admin,
             body={"displayName": "x"})

section("④ 业务护栏：最后一个管理员")
# 服务层不判权限（那是 api 层的事），所以这里用"不是本人"的 actor
# 直接验证不变量：只要只剩一个在用管理员，就不能停用或降级它。
only_admin = accounts_model.find_by_login(db, "admin")
synthetic = {"id": "someone-else", "login_name": "sys", "role": "operator"}
check("当前只有一个在用管理员",
      accounts_model.count_active_admins(db) == 1,
      str(accounts_model.count_active_admins(db)))
expect_error("不能停用最后一个管理员", ConflictError,
             accounts_service.set_user_active, db, actor=synthetic,
             user_id=only_admin["id"], active=False)
expect_error("不能把最后一个管理员降级", ConflictError,
             accounts_service.update_user, db, actor=synthetic,
             user_id=only_admin["id"], role="operator")

section("⑤ 停用 / 启用")
token_of_newop, _ = login("newop", "NewOpe2026")
check("停用前会话有效", auth.resolve(db, token_of_newop) is not None)

status, payload = call("POST", f"/api/users/{new_op['id']}/status", actor=admin,
                       body={"active": False})
check("停用成功", status == 200, f"status={status}")
check("  状态已变 disabled",
      accounts_model.find_by_id(db, new_op["id"])["status"] == "disabled")
check("  旧会话立即失效", auth.resolve(db, token_of_newop) is None)
expect_error("停用后不能登录", AuthError, call, "POST", "/api/login",
             body={"loginName": "newop", "password": "NewOpe2026"})

status, payload = call("POST", f"/api/users/{new_op['id']}/status", actor=admin,
                       body={"active": True})
check("重新启用成功", status == 200, f"status={status}")
status, _ = call("POST", "/api/login",
                 body={"loginName": "newop", "password": "NewOpe2026"})
check("  启用后又能登录", status == 200, f"status={status}")

status, payload = call("POST", f"/api/users/{new_op['id']}/status", actor=admin,
                       body={"active": True})
check("重复启用是幂等的", status == 200, f"status={status}")

expect_error("不能停用自己", ConflictError,
             call, "POST", f"/api/users/{admin['id']}/status", actor=admin,
             body={"active": False})

section("⑥ 重置口令")
token_of_newop, _ = login("newop", "NewOpe2026")
status, payload = call("POST", f"/api/users/{new_op['id']}/password", actor=admin,
                       body={"password": "Reset2026x"})
check("重置成功", status == 200, f"status={status}")
check("  不是自己，self=false", payload.get("self") is False)
check("  旧会话已失效", auth.resolve(db, token_of_newop) is None)
expect_error("旧口令不能再用", AuthError, call, "POST", "/api/login",
             body={"loginName": "newop", "password": "NewOpe2026"})
status, _ = call("POST", "/api/login",
                 body={"loginName": "newop", "password": "Reset2026x"})
check("新口令可以登录", status == 200, f"status={status}")
expect_error("新口令太弱被拒", ValidationError,
             call, "POST", f"/api/users/{new_op['id']}/password", actor=admin,
             body={"password": "12345678"})

section("⑦ 审计日志接口")
status, payload = call("GET", "/api/audit", actor=admin)
check("管理员能查审计日志", status == 200, f"status={status}")
check("  总数大于 0", payload.get("total", 0) > 0, str(payload.get("total")))
check("  带回九类动作字典", len(payload.get("actions") or []) == 9,
      str(payload.get("actions")))
check("  带回三种结果字典", payload.get("results") == ["success", "denied", "failed"],
      str(payload.get("results")))
check("  默认按时间倒序",
      all(payload["rows"][i]["occurred_at"] >= payload["rows"][i + 1]["occurred_at"]
          for i in range(len(payload["rows"]) - 1)))

_, filtered = call("GET", "/api/audit", actor=admin,
                   query={"action": ["config_change"], "limit": ["500"]})
check("按动作筛选只返回该类",
      filtered["rows"] and all(r["action"] == "config_change" for r in filtered["rows"]),
      f"{len(filtered['rows'])} 行")
check("  总数与筛选一致", filtered["total"] == len(filtered["rows"]),
      f"{filtered['total']} vs {len(filtered['rows'])}")

_, by_actor = call("GET", "/api/audit", actor=admin,
                   query={"actor": ["admin"], "limit": ["500"]})
check("按操作者（模糊）筛选生效",
      by_actor["rows"] and all("admin" in (r["actor_login"] or "")
                               for r in by_actor["rows"]),
      f"{len(by_actor['rows'])} 行")

_, denied = call("GET", "/api/audit", actor=admin,
                 query={"result": ["denied"], "limit": ["500"]})
check("按结果筛选出越权拒绝",
      denied["rows"] and all(r["result"] == "denied" for r in denied["rows"]),
      f"{len(denied['rows'])} 行")

from db import now as db_now                              # noqa: E402
today = db_now().strftime("%Y-%m-%d")
_, today_rows = call("GET", "/api/audit", actor=admin,
                     query={"since": [today], "until": [today], "limit": ["500"]})
check("按日期范围（含当天整天）筛选生效",
      today_rows["total"] >= payload["total"],
      f"{today_rows['total']} vs {payload['total']}")

_, page1 = call("GET", "/api/audit", actor=admin,
                query={"limit": ["2"], "offset": ["0"]})
check("分页：limit 生效", len(page1["rows"]) == 2, f"{len(page1['rows'])} 行")
check("  总数不受分页影响", page1["total"] == payload["total"])
_, page2 = call("GET", "/api/audit", actor=admin,
                query={"limit": ["2"], "offset": ["2"]})
check("  第二页与第一页不重复",
      page1["rows"][0]["id"] != page2["rows"][0]["id"])

_, empty_rows = call("GET", "/api/audit", actor=admin,
                     query={"action": ["export"], "limit": ["10"]})
check("没有匹配时返回空列表而不是报错",
      empty_rows["total"] == 0 and empty_rows["rows"] == [],
      str(empty_rows["total"]))

expect_error("校验人员不能查审计（403）", ForbiddenError,
             call, "GET", "/api/audit", actor=operator)

section("⑧ 备份接口")
status, payload = call("GET", "/api/backups", actor=admin)
check("管理员能看备份列表", status == 200, f"status={status}")
check("  带回数据库路径", (payload.get("db") or {}).get("path") == str(db.path),
      str((payload.get("db") or {}).get("path")))
check("  结构版本 > 0", (payload.get("db") or {}).get("version", 0) > 0,
      str((payload.get("db") or {}).get("version")))
check("  初始没有备份文件", payload.get("items") == [], str(payload.get("items")))

status, payload = call("POST", "/api/backups", actor=admin, body={})
check("立即备份 → 201", status == 201, f"status={status}")
item = payload.get("item") or {}
check("  返回备份文件名", bool(item.get("name")), str(item.get("name")))
check("  文件大小 > 0", item.get("sizeBytes", 0) > 0, str(item.get("sizeBytes")))

backup_path = backup_dir_for(db) / item.get("name", "")
check("备份文件真的落盘", backup_path.is_file(), str(backup_path))

conn = sqlite3.connect(str(backup_path))
try:
    version = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
    count = conn.execute("SELECT COUNT(*) FROM user_account").fetchone()[0]
finally:
    conn.close()
check("备份是完整数据库（有结构版本）", version and version >= 1, str(version))
check("  账户数据也在备份里",
      count == accounts_model.count_users(db),
      f"{count} vs {accounts_model.count_users(db)}")

status, payload = call("POST", "/api/backups", actor=admin, body={})
check("再备份一次 → 201", status == 201, f"status={status}")
status, payload = call("GET", "/api/backups", actor=admin)
check("列表里有两份备份", len(payload.get("items") or []) == 2,
      f"{len(payload.get('items') or [])} 份")

# 视频/附件归档：同盘硬链接优先，并写 files.json
media = TEMP / "media-test.mp4"
media.write_bytes(b"0" * 1024)
db.execute(
    "INSERT INTO file_object (id, kind, abs_path, size_bytes, mime, "
    "verification_id, created_at, notes) VALUES (?, 'video', ?, ?, ?, NULL, ?, ?)",
    ("test-media-1", str(media), 1024, "video/mp4",
     "2026-10-24T00:00:00.000+08:00", "备份测试"))
status, payload = call(
    "POST", "/api/backups", actor=admin, body={"includeFiles": True})
check("带附件归档的备份 → 201", status == 201, f"status={status}")
files = payload.get("files") or {}
check("  归档了 1 个视频文件", files.get("copied") == 1, str(files))
check("  没有缺失文件", files.get("missing") == 0, str(files))
check("  files.json 已生成", Path(files.get("manifest", "")).is_file(),
      str(files.get("manifest")))

backup_audit = db.query_one(
    "SELECT * FROM audit_log WHERE target_type = 'backup' ORDER BY occurred_at DESC")
check("备份写了审计（config_change）", backup_audit is not None
      and backup_audit["action"] == "config_change",
      (backup_audit or {}).get("detail"))

expect_error("校验人员不能备份（403）", ForbiddenError,
             call, "POST", "/api/backups", actor=operator, body={})

section("⑨ 角色矩阵说明")
matrix = security.role_matrix()
check("矩阵覆盖三个角色", [r["role"] for r in matrix] == list(security.ROLE_ORDER))
check("每行都有默认入口",
      all(r["landing"] != "—" for r in matrix),
      str([r["landing"] for r in matrix]))
check("默认入口与 landing_route 一致",
      all(r["landingRoute"] == security.landing_route(r["role"]) for r in matrix))
check("每行都有记录/操作说明",
      all(r["records"] and r["actions"] for r in matrix))

section("⑩ 重置自己的口令（最后做，会踢掉当前会话）")
status, payload = call("POST", f"/api/users/{admin['id']}/password", actor=admin,
                       body={"password": "Admin2026x"})
check("可以重置自己的口令", status == 200, f"status={status}")
check("  self=true（前端据此跳登录页）", payload.get("self") is True)
check("  自己的旧会话也失效", auth.resolve(db, admin_token) is None)
status, _ = call("POST", "/api/login",
                 body={"loginName": "admin", "password": "Admin2026x"})
check("新口令可以登录", status == 200, f"status={status}")

# --------------------------------------------------------------------------- #
db.close()
db = None
shutil.rmtree(TEMP, ignore_errors=True)

print("\n" + "=" * 76)
print(f"通过 {passed} 项，失败 {failed} 项")
print("=" * 76)
raise SystemExit(1 if failed else 0)
