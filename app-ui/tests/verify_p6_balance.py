"""P6：天平配置改为只由复核人员维护的回归测试。

覆盖：
  - 复核人员可读/新增/修改/停用天平与砝码套装；
  - 管理员、校验人员不能维护；
  - 按量程绑定砝码套装；
  - 记录模板读取权限；
  - 配置变更写审计。
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from api import routes as api_routes                          # noqa: E402
from api.request import Request                               # noqa: E402
from db import bootstrap, connect                             # noqa: E402
from services import accounts as accounts_service             # noqa: E402
from services import auth, security                           # noqa: E402
from services.errors import ForbiddenError                    # noqa: E402

TEMP = APP / ".cache" / "p6test"
DB_PATH = TEMP / "balance.db"
passed = 0
failed = 0


def check(label: str, ok: bool, detail: str = "") -> None:
    global passed, failed
    if ok:
        passed += 1
        print(f"  ✅ {label}" + (f"  —— {detail}" if detail else ""))
    else:
        failed += 1
        print(f"  ❌ {label}" + (f"  —— {detail}" if detail else ""))


def call(method: str, path: str, *, body=None, query=None,
         actor=None) -> tuple[int, dict]:
    request = Request(db=db, method=method, path=path, query=query or {},
                      body=body or {}, actor=actor, client_ip="127.0.0.1",
                      user_agent="verify-p6", is_local=True)
    return api_routes.dispatch(request)


def login(name: str, password: str = security.DEFAULT_PASSWORD) -> dict:
    status, payload = call("POST", "/api/login",
                           body={"loginName": name, "password": password})
    assert status == 200, (name, status, payload)
    return auth.resolve(db, payload["token"])["user"]


def forbidden(method: str, path: str, *, actor, body=None) -> bool:
    try:
        call(method, path, actor=actor, body=body)
    except ForbiddenError:
        return True
    return False


if TEMP.exists():
    shutil.rmtree(TEMP)
TEMP.mkdir(parents=True)
db = connect(DB_PATH)
bootstrap(db)
accounts_service.seed_initial_accounts(db)

admin = login("admin")
reviewer = login("reviewer")
operator = login("operator")

print("=" * 76)
print("① 天平配置权限：只有复核人员可维护")
print("=" * 76)
status, payload = call("GET", "/api/balances", actor=reviewer)
check("复核人员能读取天平清单", status == 200, f"status={status}")
check("  初始为空", payload.get("balances") == [], str(payload.get("balances")))
check("管理员不能读取天平清单",
      forbidden("GET", "/api/balances", actor=admin))
check("校验人员不能读取天平清单",
      forbidden("GET", "/api/balances", actor=operator))
check("管理员不能读取砝码套装",
      forbidden("GET", "/api/weight-sets", actor=admin))

print("=" * 76)
print("② 复核人员维护砝码套装与天平")
print("=" * 76)
status, payload = call("POST", "/api/weight-sets", actor=reviewer, body={
    "setNo": "ADMIN-SET", "nominals": [200, 50, 10], "note": "复核人员维护",
})
check("新增砝码套装 → 201", status == 201, f"status={status}")
set_id = payload["weightSet"]["id"]
status, payload = call("POST", "/api/balances", actor=reviewer, body={
    "serialNo": "ADMIN-BAL-001", "model": "FA2204B", "department": "分析室",
    "rangeType": "single", "ruleVersion": "V1.0",
    "ranges": [{
        "maxValueG": 220, "divisionMg": 0.1, "tolerancePct": 0.05,
        "weightSetId": set_id, "usedNominals": [200, 50, 10],
    }],
})
check("新增天平 → 201", status == 201, f"status={status}")
balance = payload["balance"]
check("  按量程绑定砝码套装",
      balance["ranges"][0].get("weightSetNo") == "ADMIN-SET",
      str(balance["ranges"][0].get("weightSetNo")))
check("  按量程固定三个砝码",
      len(balance["ranges"][0].get("usedWeights") or []) == 3,
      str(balance["ranges"][0].get("usedWeights")))

check("管理员不能新增天平",
      forbidden("POST", "/api/balances", actor=admin, body={
          "serialNo": "REVIEWER-BAL", "rangeType": "single",
          "ranges": [{"maxValueG": 220, "divisionMg": 0.1}]}))
status, payload = call("PATCH", f"/api/balances/{balance['id']}", actor=reviewer,
                       body={"department": "分析二室"})
check("复核人员能修改天平", status == 200
      and payload["balance"]["department"] == "分析二室", f"status={status}")
check("管理员不能修改天平",
      forbidden("PATCH", f"/api/balances/{balance['id']}", actor=admin,
                body={"department": "越权"}))

print("=" * 76)
print("③ 停用不删除")
print("=" * 76)
status, payload = call("POST", f"/api/balances/{balance['id']}/status", actor=reviewer,
                       body={"active": False})
check("复核人员可停用天平", status == 200
      and payload["balance"]["status"] == "disabled", f"status={status}")
status, payload = call("GET", "/api/balances", actor=reviewer)
check("停用后仍在清单里（保留历史）",
      any(item["id"] == balance["id"] and item["status"] == "disabled"
          for item in payload["balances"]))

print("=" * 76)
print("④ 记录模板读取权限")
print("=" * 76)
status, payload = call("GET", "/api/templates", actor=reviewer)
check("复核人员能读取模板（用于天平绑定）", status == 200, f"status={status}")
status, _ = call("GET", "/api/templates", actor=admin)
check("管理员仍可读取模板", status == 200, f"status={status}")
check("校验人员不能读取模板",
      forbidden("GET", "/api/templates", actor=operator))

audit = db.query_one(
    "SELECT * FROM audit_log WHERE action = 'config_change' "
    "AND target_type = 'balance' ORDER BY occurred_at DESC")
check("天平变更写审计", audit is not None, (audit or {}).get("detail"))

db.close()
print()
print(f"通过 {passed} 项，失败 {failed} 项")
raise SystemExit(1 if failed else 0)
