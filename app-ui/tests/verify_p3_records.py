"""P3/P4/P5 的回归验证：记录持久化、判定、提交与复核闭环。

    ..\\.venv\\Scripts\\python.exe -X utf8 tests\\verify_p3_records.py

覆盖：
  - 从识别结果生成草稿：九次校验、单位校验、记录号、配置快照
  - ±0.05% 判定：边界值合格、超差不合格、总体结论
  - 提交 / 确认 / 退回 / 重新提交的状态机与版本痕迹
  - 权限隔离：操作者只看自己的记录，复核人员看全部
  - 查询筛选、详情分组、趋势点与超差点
  - 快照冻结：改天平量程不影响历史记录
  - 演示数据种子（db.seed_demo）
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path
from datetime import datetime, timedelta

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

import job                                                    # noqa: E402
from api import routes as api_routes                          # noqa: E402
from api.request import Request                               # noqa: E402
from db import bootstrap, connect                             # noqa: E402
from db import seed_demo                                      # noqa: E402
from models import balance as balance_model                   # noqa: E402
from models import verification as vmodel                     # noqa: E402
from models import weights as weights_model                   # noqa: E402
from services import accounts as accounts_service             # noqa: E402
from services import auth, security                           # noqa: E402
from services import verification as service                  # noqa: E402
from services.errors import (                                 # noqa: E402
    AuthError,
    ConflictError,
    ForbiddenError,
    ValidationError,
)

TEMP = APP / ".cache" / "p3test"
DB_PATH = TEMP / "balance.db"
DB2_PATH = TEMP / "demo.db"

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


def expect_error(label: str, exc_type, fn, *args, **kwargs) -> None:
    try:
        fn(*args, **kwargs)
    except exc_type as exc:
        check(label, True, str(exc)[:56])
    except Exception as exc:                        # noqa: BLE001
        check(label, False, f"抛的是 {type(exc).__name__}: {exc}")
    else:
        check(label, False, "竟然成功了")


def call(method: str, path: str, *, body=None, query=None, actor=None) -> tuple[int, dict]:
    request = Request(db=db, method=method, path=path, query=query or {},
                      body=body or {}, actor=actor, client_ip="127.0.0.1",
                      user_agent="verify-p3", is_local=True)
    return api_routes.dispatch(request)


def login(login_name: str, password: str = security.DEFAULT_PASSWORD) -> dict:
    status, payload = call("POST", "/api/login",
                           body={"loginName": login_name, "password": password})
    if status != 200:
        raise AssertionError(f"{login_name} 登录失败：{status} {payload}")
    return auth.resolve(db, payload["token"])["user"]


def measurement(nominal: float, display: str, unit: str = "g", seconds: float = 900) -> dict:
    decimals = len(display.split(".")[1]) if "." in display else 0
    value = float(display) / 1000 if unit == "mg" else float(display)
    return {
        "status": "matched",
        "standard_value_g": nominal,
        "display_value": display,
        "display_unit": unit,
        "display_decimal_places": decimals,
        "measured_value": value,
        "measurement_datetime": (datetime.fromisoformat("2026-10-21T10:00:00+08:00") + timedelta(seconds=seconds)).isoformat(timespec="seconds"),
        "display_reading_timestamp": seconds,
        "confidence": 0.95,
    }


def make_result(*, groups=None, unit: str = "g", date: str = "2026-10-21") -> dict:
    """构造一份 result.json（默认九次全部合格）。"""
    groups = groups or (
        ("200.0001", "200.0002", "200.0001"),
        ("50.0001", "50.0001", "50.0002"),
        ("10.0000", "10.0001", "10.0000"),
    )
    nominals = (200.0, 50.0, 10.0)
    measurements = []
    for group_index, values in enumerate(groups):
        for display in values:
            measurements.append(measurement(
                nominals[group_index], display, unit, 900 + len(measurements) * 60))
    return {
        "balance_id": "DZTP170911C",
        "time_origin": {"status": "date_only", "calendar_date": date},
        "measurements": measurements,
    }


def fill_conditions(record_id, actor):
    # 正式提交夹具显式满足新必填规则；另有专项测试验证缺失时被拒绝。
    service.set_conditions(db, actor=actor, record_id=record_id, cleanliness="ok",
        level_status="ok", inner_calib_result="pass", outer_calib_result="pass",
        abnormal_note="合成超差样例，已登记并停用待检修")


# --------------------------------------------------------------------------- #
if TEMP.exists():
    shutil.rmtree(TEMP)
TEMP.mkdir(parents=True)

section("① 台账夹具：天平 / 量程 / 砝码套装")
db = connect(DB_PATH)
bootstrap(db)
accounts_service.seed_initial_accounts(db)

balance_id = balance_model.insert(
    db, serial_no="DZTP170911C", model="FA2204B", department="化学室",
    range_type="single", status="active", rule_version="F001 · V1.3")
balance_model.insert_range(
    db, balance_id=balance_id, range_index=1, max_value_g=220.0,
    division_mg=0.1, tolerance_pct=0.05)
weight_set_id = weights_model.insert_set(db, set_no="FM2512920")
for nominal in (200.0, 50.0, 10.0):
    weights_model.insert_item(db, set_id=weight_set_id, nominal_g=nominal)

check("天平可按唯一号找到",
      balance_model.find_by_serial(db, "DZTP170911C")["id"] == balance_id)
check("量程 220 g / 0.1 mg / ±0.05%",
      balance_model.ranges_of(db, balance_id)[0]["tolerance_pct"] == 0.05)
check("砝码套装含三个标称值",
      [row["nominal_g"] for row in weights_model.items_of(db, weight_set_id)]
      == [200.0, 50.0, 10.0])

operator = login("operator")
reviewer = login("reviewer")
admin = login("admin")
accounts_service.create_user(
    db, actor=admin, login_name="op2", display_name="第二操作员",
    role="operator", password="Op2Pass2026")
operator2 = login("op2", "Op2Pass2026")

section("② 生成草稿：九次、编号、快照、判定")
result = make_result()
payload = service.create_from_run(
    db, actor=operator, result=result,
    video=None, weight_set_id=weight_set_id, verified_on="2026-10-21")
record = payload["record"]
check("生成草稿成功", record["status"] == "draft", record["status"])
check("记录号按日期生成", record["recordNo"] == "R-20261021-001", record["recordNo"])
check("总体结论为合格", record["overallResult"] == "pass", record["resultLabel"])
check("九次明细入库", len(payload["measurements"]) == 9,
      str(len(payload["measurements"])))
check("按三组分组", [(g["nominalG"], len(g["items"])) for g in payload["groups"]]
      == [(200, 3), (50, 3), (10, 3)], str([(g["nominalG"], len(g["items"])) for g in payload["groups"]]))
check("序号 1..9 连续",
      [m["seq"] for m in payload["measurements"]] == list(range(1, 10)))
check("原始示值保留字符串与末位零",
      payload["measurements"][0]["rawDisplayValue"] == "200.0001",
      payload["measurements"][0]["rawDisplayValue"])
check("上下限按 ±0.05% 计算：200 g → 199.9 / 200.1",
      (payload["groups"][0]["lowerLimitG"], payload["groups"][0]["upperLimitG"])
      == (199.9, 200.1),
      f'{payload["groups"][0]["lowerLimitG"]} / {payload["groups"][0]["upperLimitG"]}')
check("快照冻结了容差", record["snapshot"]["tolerance_pct"] == 0.05,
      str(record["snapshot"]["tolerance_pct"]))
check("快照含三组砝码限值", len(record["snapshot"]["weights"]) == 3,
      str(len(record["snapshot"]["weights"])))
check("版本痕迹：create", record["versions"][0]["change_type"] == "create",
      record["versions"][0]["changeLabel"])
check("审计里有 import",
      db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'import'") >= 1)

section("③ 判定边界：等于上下限算合格")
result_boundary = make_result(groups=(
    ("200.1000", "199.9000", "200.0000"),
    ("50.0250", "49.9750", "50.0000"),
    ("10.0050", "9.9950", "10.0000"),
))
boundary = service.create_from_run(
    db, actor=operator, result=result_boundary,
    weight_set_id=weight_set_id, verified_on="2026-10-21")["record"]
check("恰好等于上下限 → 全部合格", boundary["overallResult"] == "pass",
      boundary["resultLabel"])

result_over = make_result(groups=(
    ("200.1001", "200.0000", "200.0000"),
    ("50.0000", "50.0000", "50.0000"),
    ("10.0000", "10.0000", "10.0000"),
))
over = service.create_from_run(
    db, actor=operator, result=result_over,
    weight_set_id=weight_set_id, verified_on="2026-10-21")
check("超出上限 0.0001 g → 总体不合格",
      over["record"]["overallResult"] == "fail",
      over["record"]["resultLabel"])
check("只有那一条判不合格",
      sum(1 for m in over["measurements"] if m["judgement"] == "fail") == 1)

# 推进到已确认，供后面的“按结论筛选”和趋势使用
fill_conditions(over["record"]["id"], operator)
service.submit_record(db, actor=operator, record_id=over["record"]["id"])
service.confirm_record(db, actor=reviewer, record_id=over["record"]["id"])

section("④ 生成记录的拒绝条件")
bad_unit = make_result()
bad_unit["measurements"][0]["display_unit"] = None
expect_error("单位无法识别 → 拒绝", ValidationError, service.create_from_run,
             db, actor=operator, result=bad_unit, weight_set_id=weight_set_id,
             verified_on="2026-10-21")

unmatched = make_result()
unmatched["measurements"][3]["status"] = "unmatched"
expect_error("有一次未匹配 → 拒绝", ValidationError, service.create_from_run,
             db, actor=operator, result=unmatched, weight_set_id=weight_set_id,
             verified_on="2026-10-21")

eight = make_result()
eight["measurements"].pop()
expect_error("只有 8 次 → 拒绝", ValidationError, service.create_from_run,
             db, actor=operator, result=eight, weight_set_id=weight_set_id,
             verified_on="2026-10-21")

wrong_group = make_result()
for item in wrong_group["measurements"][6:9]:
    item["standard_value_g"] = 50.0
expect_error("两组同标称值（实际 2 组）→ 拒绝", ValidationError,
             service.create_from_run, db, actor=operator, result=wrong_group,
             weight_set_id=weight_set_id, verified_on="2026-10-21")

unknown_balance = make_result()
unknown_balance["balance_id"] = "NOT-REGISTERED"
expect_error("天平未登记 → 拒绝", ValidationError, service.create_from_run,
             db, actor=operator, result=unknown_balance,
             weight_set_id=weight_set_id, verified_on="2026-10-21")

expect_error("没有选砝码套装 → 拒绝", ValidationError, service.create_from_run,
             db, actor=operator, result=make_result(),
             verified_on="2026-10-21")

section("⑤ 提交 / 确认 / 退回")
record_id = record["id"]
expect_error("别人不能提交我的记录", ForbiddenError, service.submit_record,
             db, actor=operator2, record_id=record_id)

fill_conditions(record_id, operator)
conditions_version = service.get_record(db, record_id, actor=operator)["record"]["versionNo"]
submitted = service.submit_record(db, actor=operator, record_id=record_id)["record"]
check("提交后进入待复核", submitted["status"] == "pending_review",
      submitted["statusLabel"])
check("版本号 +1", submitted["versionNo"] == conditions_version + 1, str(submitted["versionNo"]))
check("有校验人员签字时间", bool(submitted["submittedAt"]))
check("版本痕迹：submit",
      submitted["versions"][-1]["change_type"] == "submit",
      submitted["versions"][-1]["changeLabel"])
expect_error("待复核不能重复提交", ConflictError, service.submit_record,
             db, actor=operator, record_id=record_id)

expect_error("操作员不能确认复核", ForbiddenError, call, "POST",
             f"/api/records/{record_id}/confirm", actor=operator, body={})

confirmed = service.confirm_record(
    db, actor=reviewer, record_id=record_id, note="核对无误")["record"]
check("复核确认后状态为已确认", confirmed["status"] == "confirmed",
      confirmed["statusLabel"])
check("确认后锁定", bool(confirmed["lockedAt"]))
check("记录复核人员", confirmed["reviewer"]["name"] == "齐一",
      str(confirmed["reviewer"]["name"]))
check("版本号再 +1", confirmed["versionNo"] == submitted["versionNo"] + 1, str(confirmed["versionNo"]))
expect_error("已确认不能再确认", ConflictError, service.confirm_record,
             db, actor=reviewer, record_id=record_id)

# 退回流程
reject_target = service.create_from_run(
    db, actor=operator, result=make_result(groups=(
        ("200.0003", "200.0002", "200.0001"),
        ("50.0001", "50.0002", "50.0001"),
        ("10.0001", "10.0000", "10.0001"),
    )), weight_set_id=weight_set_id, verified_on="2026-10-22")
reject_id = reject_target["record"]["id"]
fill_conditions(reject_id, operator)
service.submit_record(db, actor=operator, record_id=reject_id)

expect_error("退回必须填原因", ValidationError, service.reject_record,
             db, actor=reviewer, record_id=reject_id, reason="   ")

rejected = service.reject_record(
    db, actor=reviewer, record_id=reject_id, reason="第 2 次示值需人工核对")["record"]
check("退回后状态为已退回", rejected["status"] == "rejected",
      rejected["statusLabel"])
check("退回原因已保存", rejected["rejectReason"] == "第 2 次示值需人工核对",
      str(rejected["rejectReason"]))
check("版本痕迹：reject",
      rejected["versions"][-1]["change_type"] == "reject")

resubmitted = service.submit_record(db, actor=operator,
                                    record_id=reject_id)["record"]
check("退回后可重新提交", resubmitted["status"] == "pending_review",
      resubmitted["statusLabel"])
check("重新提交的版本类型是 resubmit",
      resubmitted["versions"][-1]["change_type"] == "resubmit",
      resubmitted["versions"][-1]["changeLabel"])

section("⑥ 列表、筛选与权限隔离")
second = service.create_from_run(
    db, actor=operator2, result=make_result(groups=(
        ("200.0002", "200.0002", "200.0002"),
        ("50.0001", "50.0001", "50.0001"),
        ("10.0000", "10.0000", "10.0000"),
    )), weight_set_id=weight_set_id, verified_on="2026-10-22")["record"]
fill_conditions(second["id"], operator2)
service.submit_record(db, actor=operator2, record_id=second["id"])

pending = service.list_records(db, actor=reviewer, statuses=["pending_review"])
check("复核人员看到全部待复核", pending["total"] >= 2, str(pending["total"]))
check("列表带天平与人员姓名",
      all(row["balanceSerial"] and row["operatorName"] for row in pending["rows"]))
check("列表带状态与结论标签",
      all(row["statusLabel"] and row["resultLabel"] for row in pending["rows"]))

own = service.list_records(db, actor=operator)
check("检验人员可查看不同检验人员的记录",
      {row["operatorId"] for row in own["rows"]} >= {operator["id"], operator2["id"]},
      str({row["operatorLogin"] for row in own["rows"]}))
check("  能看到第二操作员的记录",
      any(row["recordNo"] == second["recordNo"] for row in own["rows"]))
check("第二操作员能看到自己刚提交的记录",
      service.list_records(db, actor=operator2, statuses=["pending_review"])["total"] >= 1)

by_result = service.list_records(db, actor=reviewer, results=["fail"])
check("按结论筛选：不合格", by_result["total"] >= 1
      and all(row["result"] == "fail" for row in by_result["rows"]),
      str(by_result["total"]))

by_range = service.list_records(db, actor=reviewer, since="2026-10-22",
                                until="2026-10-22")
check("按日期范围筛选",
      by_range["total"] >= 2
      and all(row["verifiedOn"] == "2026-10-22" for row in by_range["rows"]),
      str(by_range["total"]))

detail = service.get_record(db, record_id, actor=reviewer)
check("复核人员能看详情", detail["record"]["recordNo"] == record["recordNo"])
detail_other = service.get_record(db, second["id"], actor=operator)
check("检验人员能看别人的记录详情",
      detail_other["record"]["recordNo"] == second["recordNo"])

section("⑦ API 路由与权限")
class StubJob:
    status = "done"
    video = None
    video_info = {}

    def __init__(self, raw):
        self.result = job.RecognitionResult(raw=raw, output_dir=APP, seconds=1.0)


job._current = StubJob(make_result(date="2026-10-23"))
status, payload = call("POST", "/api/records", actor=operator, body={
    "weightSetId": weight_set_id, "verifiedOn": "2026-10-23"})
check("POST /api/records → 201", status == 201, f"status={status}")
api_record_id = (payload.get("record") or {}).get("id")
check("  返回记录号", (payload.get("record") or {}).get("recordNo")
      == "R-20261023-001", str((payload.get("record") or {}).get("recordNo")))
fill_conditions(api_record_id, operator)
status, payload = call("POST", f"/api/records/{api_record_id}/submit", actor=operator,
                       body={})
check("POST .../submit → 200", status == 200, f"status={status}")
expect_error("复核人员不能提交（403）", ForbiddenError, call, "POST",
             f"/api/records/{api_record_id}/submit", actor=reviewer, body={})
expect_error("操作员不能退回（403）", ForbiddenError, call, "POST",
             f"/api/records/{api_record_id}/reject", actor=operator,
             body={"reason": "x"})
job._current = None

status, payload = call("GET", "/api/records/trend", actor=reviewer,
                       query={"balance": [balance_id], "nominal": ["200"]})
check("GET /api/records/trend 命中趋势而不是详情",
      status == 200 and "points" in payload, f"status={status}")
status, payload = call("GET", "/api/records/nominals", actor=reviewer,
                       query={"balance": [balance_id]})
check("GET /api/records/nominals → 200", status == 200, f"status={status}")
check("  返回 200 g 标称值", 200 in (payload.get("nominals") or []),
      str(payload.get("nominals")))
status, payload = call("GET", "/api/records/nominals", actor=operator,
                       query={"balance": [balance_id]})
check("检验人员可用趋势接口", status == 200, f"status={status}")
status, payload = call("GET", f"/api/records/{record_id}", actor=reviewer)
check("GET /api/records/{id} → 200", status == 200, f"status={status}")
status, payload = call("GET", "/api/records", actor=reviewer)
check("GET /api/records → 200", status == 200, f"status={status}")
expect_error("未登录看记录列表 → AuthError", AuthError, call, "GET", "/api/records")

status, payload = call("GET", "/api/record-options", actor=operator)
check("GET /api/record-options → 200", status == 200, f"status={status}")
check("  带回天平与砝码套装",
      len(payload.get("balances") or []) == 1
      and len(payload.get("weightSets") or []) == 1)

section("⑧ 趋势：数据点、上下限与超差点")
trend = service.trend(db, actor=reviewer, balance_id=balance_id, nominal_g=200)
check("趋势返回数据点", len(trend["points"]) > 0, str(len(trend["points"])))
check("每个点都带上限/下限",
      all(point["lower"] is not None and point["upper"] is not None
          for point in trend["points"]))
check("能识别超差点", trend["stats"]["outliers"] >= 1,
      str(trend["stats"]))
check("超差点就是 200.1001 那条",
      any(point["value"] > point["upper"] for point in trend["points"]
          if point["outlier"]))
check("统计里的记录数与点数自洽",
      trend["stats"]["measurements"] == len(trend["points"]))
check("砝码标称值列表带 200", 200 in trend["nominals"], str(trend["nominals"]))
check("趋势只统计已确认记录",
      all(service.get_record(db, point["recordId"], actor=reviewer)
          ["record"]["status"] == "confirmed" for point in trend["points"][:3]))

section("⑨ 快照冻结：改清单不影响历史")
old_limits = (detail["groups"][0]["lowerLimitG"], detail["groups"][0]["upperLimitG"])
range_row = balance_model.ranges_of(db, balance_id)[0]
balance_model.update_range(db, range_row["id"], max_value_g=220.0,
                           division_mg=0.1, tolerance_pct=0.10)
after = service.get_record(db, record_id, actor=reviewer)
check("历史记录的上下限不变",
      (after["groups"][0]["lowerLimitG"], after["groups"][0]["upperLimitG"])
      == old_limits,
      f'{after["groups"][0]["lowerLimitG"]} / {after["groups"][0]["upperLimitG"]}')
new_record = service.create_from_run(
    db, actor=operator, result=make_result(), weight_set_id=weight_set_id,
    verified_on="2026-10-24")["record"]
check("新记录用新容差（±0.10%）",
      new_record["snapshot"]["tolerance_pct"] == 0.10,
      str(new_record["snapshot"]["tolerance_pct"]))
check("新记录限值范围更宽（199.8 / 200.2）",
      (service.get_record(db, new_record["id"], actor=reviewer)
       ["groups"][0]["lowerLimitG"],
       service.get_record(db, new_record["id"], actor=reviewer)
       ["groups"][0]["upperLimitG"]) == (199.8, 200.2))

section("⑩ 演示数据种子")
db.close()
db = connect(DB2_PATH)
bootstrap(db)
accounts_service.seed_initial_accounts(db)
seeded = seed_demo.seed_database(db, with_records=True)
check("写入 9 条演示记录", seeded["records"] == 9, str(seeded["records"]))
check("  3 条待复核 / 6 条已确认",
      (seeded["pending"], seeded["confirmed"]) == (3, 6),
      f'{seeded["pending"]} / {seeded["confirmed"]}')
check("重复调用不重复写入",
      seed_demo.seed_database(db, with_records=True)["skipped"] is True)

demo_reviewer = login("qiyi")
demo_pending = service.list_records(db, actor=demo_reviewer,
                                    statuses=["pending_review"])
check("演示数据的待复核队列是 3 条", demo_pending["total"] == 3,
      str(demo_pending["total"]))
demo_all = service.list_records(db, actor=demo_reviewer)
check("全部记录（不含草稿）是 9 条", demo_all["total"] == 9, str(demo_all["total"]))
demo_balance = balance_model.find_by_serial(db, "DZTP170911C")
demo_trend = service.trend(db, actor=demo_reviewer,
                           balance_id=demo_balance["id"], nominal_g=200)
check("演示趋势含超差点", demo_trend["stats"]["outliers"] >= 1,
      str(demo_trend["stats"]))
check("演示趋势记录数正确", demo_trend["stats"]["records"] == 4,
      str(demo_trend["stats"]["records"]))
demo_detail = service.get_record(db, demo_pending["rows"][0]["id"],
                                 actor=demo_reviewer)
check("演示记录有九次明细",
      len(demo_detail["measurements"]) == 9,
      str(len(demo_detail["measurements"])))
check("演示记录有一份版本痕迹",
      len(demo_detail["record"]["versions"]) >= 2,
      str(len(demo_detail["record"]["versions"])))
check("演示数据也写审计",
      db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'import'") >= 9,
      str(db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'import'")))

# --------------------------------------------------------------------------- #
db.close()
db = None
shutil.rmtree(TEMP, ignore_errors=True)

print("\n" + "=" * 76)
print(f"通过 {passed} 项，失败 {failed} 项")
print("=" * 76)
raise SystemExit(1 if failed else 0)
