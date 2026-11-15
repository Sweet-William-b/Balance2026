"""演示账户与台账种子；默认不写任何校验记录。

用法::

    cd app-ui
    ..\\python\\python.exe -X utf8 -m db.seed_demo

    # 仅自动化测试使用：额外写 9 条合成记录
    ..\\python\\python.exe -X utf8 -m db.seed_demo --with-records

★ 生产演示只写账户、天平、砝码套装，不伪造校验记录。
★ 真实记录必须由「新建校验 → 生成记录」产生。
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta
from decimal import Decimal

from db import DatabaseError, bootstrap, connect, default_db_path, new_id, now_iso
from models import accounts as accounts_model
from models import balance as balance_model
from models import verification as vmodel
from models import weights as weights_model
from services.audit import record as audit_record
from services.accounts import seed_initial_accounts
from services.security import DEFAULT_PASSWORD, hash_password
from services.verification import judge, limits_for

TOLERANCE_PCT = 0.05

#: 额外演示人员：(登录名, 姓名, 角色)
DEMO_USERS = (
    ("liyi", "李一", "operator"),
    ("lier", "李二", "operator"),
    ("lisan", "李三", "operator"),
    ("qiyi", "齐一", "reviewer"),
)

#: 演示天平：(唯一号, 型号, 科室, 量程类型, 规则版本, 量程参数)
DEMO_BALANCES = (
    ("DZTP170911C", "FA2204B", "化学室", "single", "F001 · V1.3", (220.0, 0.1)),
    ("SJS2605002", "FA3204B", "化学室", "single", "F002 · V1.3", (320.0, 0.1)),
)

DEMO_WEIGHT_SETS = (
    ("FM2512920", (200.0, 50.0, 10.0)),
    ("FM2512921", (200.0, 50.0, 10.0)),
)

#: 每条记录的 3 组 × 3 次示值。
#: 单位 ``g`` 存 4 位小数；``mg`` 存 1 位小数（换算后仍是 g）。
_NORMAL = (
    ("200.0001", "200.0002", "200.0001"),
    ("50.0001", "50.0001", "50.0002"),
    ("10.0000", "10.0001", "10.0000"),
)
_MILD = (
    ("200.0003", "200.0001", "200.0004"),
    ("50.0002", "50.0001", "50.0001"),
    ("10.0001", "10.0002", "10.0001"),
)
_MG = (
    ("200000.1", "200000.2", "200000.1"),
    ("50000.1", "50000.2", "50000.1"),
    ("10000.0", "10000.1", "10000.1"),
)
#: 09-22 那条：第二个 200 g 超差（上限 200.1000）
_FAIL = (
    ("200.0002", "200.1004", "200.0003"),
    ("50.0001", "50.0002", "50.0001"),
    ("10.0001", "10.0001", "10.0002"),
)

#: (记录号尾号, 日期, 天平号, 操作者, 状态, 示值)
RECORDS = (
    ("001", "2026-09-25", "DZTP170911C", "liyi", "pending_review", _NORMAL, "g"),
    ("003", "2026-09-25", "DZTP170911C", "lier", "pending_review", _MILD, "g"),
    ("004", "2026-09-25", "SJS2605002", "lisan", "pending_review", _NORMAL, "g"),
    ("017", "2026-09-24", "DZTP170911C", "lier", "confirmed", _MILD, "g"),
    ("014", "2026-09-23", "SJS2605002", "liyi", "confirmed", _MG, "mg"),
    ("009", "2026-09-22", "DZTP170911C", "lier", "confirmed", _FAIL, "g"),
    ("006", "2026-09-21", "DZTP170911C", "liyi", "confirmed", _NORMAL, "g"),
    ("004", "2026-09-20", "DZTP170911C", "liyi", "confirmed", _NORMAL, "g"),
    ("002", "2026-09-19", "SJS2605002", "lier", "confirmed", _NORMAL, "g"),
)

#: 九次测量的视频时间轴位置（秒）
OFFSETS = (900, 1020, 1140, 1320, 1440, 1560, 1740, 1860, 1980)


def _decimals(text: str) -> int:
    return len(text.split(".")[1]) if "." in text else 0


def _normalized(text: str, unit: str) -> Decimal:
    return Decimal(text) / Decimal(1000) if unit == "mg" else Decimal(text)


def _ensure_users(db) -> dict[str, dict]:
    credential = hash_password(DEFAULT_PASSWORD)
    employee_nos = {"liyi": "JY101", "lier": "JY102", "lisan": "JY103"}
    for login_name, display_name, role in DEMO_USERS:
        row = accounts_model.find_by_login(db, login_name)
        if row is None:
            accounts_model.insert_user(
                db, login_name=login_name, display_name=display_name, role=role,
                employee_no=employee_nos.get(login_name),
                created_by=None, must_change_pwd=False, **credential)
        elif employee_nos.get(login_name) and not row.get("employee_no"):
            accounts_model.update_profile(
                db, row["id"], employee_no=employee_nos[login_name])
    return {
        login: accounts_model.find_by_login(db, login) for login, _, _ in DEMO_USERS
    }


def _ensure_balances(db) -> dict[str, dict]:
    for serial_no, model, department, range_type, rule_version, ranges in DEMO_BALANCES:
        balance = balance_model.find_by_serial(db, serial_no)
        if balance is None:
            balance_id = balance_model.insert(
                db, serial_no=serial_no, model=model, department=department,
                range_type=range_type, status="active", rule_version=rule_version,
                note="演示数据")
            for index, (max_value, division) in enumerate([ranges], start=1):
                balance_model.insert_range(
                    db, balance_id=balance_id, range_index=index,
                    max_value_g=max_value, division_mg=division,
                    tolerance_pct=TOLERANCE_PCT)
    return {
        serial: balance_model.find_by_serial(db, serial)
        for serial, *_ in DEMO_BALANCES
    }


def _ensure_weight_sets(db) -> dict[str, dict]:
    for set_no, nominals in DEMO_WEIGHT_SETS:
        weight_set = weights_model.find_by_set_no(db, set_no)
        if weight_set is None:
            set_id = weights_model.insert_set(db, set_no=set_no, note="演示数据")
            for nominal in nominals:
                weights_model.insert_item(db, set_id=set_id, nominal_g=nominal)
    return {
        set_no: weights_model.find_by_set_no(db, set_no)
        for set_no, _ in DEMO_WEIGHT_SETS
    }


def _measurement_rows(values, unit: str, start: datetime) -> list[dict]:
    rows = []
    seq = 0
    for group_index, group in enumerate(values, start=1):
        nominal = Decimal(str((200.0, 50.0, 10.0)[group_index - 1]))
        lower, upper = limits_for(nominal, TOLERANCE_PCT)
        for repeat_index, display in enumerate(group, start=1):
            seq += 1
            normalized = _normalized(display, unit)
            measured_at = start + timedelta(seconds=OFFSETS[seq - 1])
            rows.append({
                "seq": seq,
                "group_index": group_index,
                "repeat_index": repeat_index,
                "nominal": nominal,
                "display": display,
                "unit": unit,
                "decimals": _decimals(display),
                "normalized": normalized,
                "lower": lower,
                "upper": upper,
                "judgement": judge(normalized, lower, upper),
                "measured_at": measured_at.isoformat(timespec="seconds"),
                "offset": OFFSETS[seq - 1],
            })
    return rows


def seed_database(db, *, with_records: bool = False) -> dict:
    """写入演示账户/台账；``with_records`` 仅供自动化测试。"""
    if with_records and vmodel.exists_any(db):
        return {"skipped": True, "reason": "库里已有校验记录"}

    # ★ 先装内置账户（admin/operator/operator2/reviewer）。
    seed_initial_accounts(db)

    users = _ensure_users(db)
    balances = _ensure_balances(db)
    weight_sets = _ensure_weight_sets(db)
    created = 0

    if not with_records:
        return {"skipped": False, "records": 0,
                "pending": 0, "confirmed": 0}

    with db.transaction():
        for tail, day, serial, login, status, values, unit in RECORDS:
            balance = balances[serial]
            operator = users[login]
            reviewer = users["qiyi"] if status == "confirmed" else None
            weight_set = weight_sets["FM2512920"]

            start = datetime.fromisoformat(day + "T09:00:00+08:00")
            rows = _measurement_rows(values, unit, start)
            overall = ("pass" if all(r["judgement"] == "pass" for r in rows)
                       else "fail")

            verification_id = new_id()
            record_no = f"R-{day.replace('-', '')}-{tail}"
            vmodel.insert(
                db, verification_id=verification_id, record_no=record_no,
                status="draft", version_no=1, balance_id=balance["id"],
                weight_set_id=weight_set["id"], department=balance.get("department"),
                operator_id=operator["id"], video_file_id=None,
                video_started_at=start.isoformat(timespec="seconds"),
                verified_on=day, time_status="complete", overall_result=overall,
                remark="无", created_at=now_iso(), created_by=operator["id"])

            for row in rows:
                vmodel.insert_measurement(
                    db, measurement_id=new_id(), verification_id=verification_id,
                    seq=row["seq"], group_index=row["group_index"],
                    repeat_index=row["repeat_index"], nominal_g=float(row["nominal"]),
                    raw_display_value=row["display"], raw_display_unit=row["unit"],
                    decimal_places=row["decimals"],
                    normalized_g=float(row["normalized"]),
                    lower_limit_g=float(row["lower"]),
                    upper_limit_g=float(row["upper"]),
                    judgement=row["judgement"], measured_at=row["measured_at"],
                    video_offset_sec=row["offset"], confidence=0.96)

            ranges = balance_model.ranges_of(db, balance["id"])
            selected = ranges[0]
            snapshot_id = new_id()
            vmodel.insert_snapshot(
                db, snapshot_id=snapshot_id, verification_id=verification_id,
                balance_serial_no=balance["serial_no"],
                balance_model=balance.get("model"),
                range_index=selected["range_index"],
                max_value_g=selected["max_value_g"],
                division_mg=selected["division_mg"],
                tolerance_pct=selected["tolerance_pct"],
                rule_version=balance.get("rule_version"),
                weight_set_no=weight_set["set_no"], captured_at=now_iso())
            for group_index in (1, 2, 3):
                first = rows[(group_index - 1) * 3]
                vmodel.insert_snapshot_weight(
                    db, weight_id=new_id(), snapshot_id=snapshot_id,
                    nominal_g=float(first["nominal"]),
                    lower_limit_g=float(first["lower"]),
                    upper_limit_g=float(first["upper"]), repeat_count=3)

            vmodel.insert_version(
                db, version_id=new_id(), verification_id=verification_id,
                version_no=1, change_type="create", changed_at=now_iso(),
                changed_by=operator["id"],
                after_value=f"status=draft;record_no={record_no};overall={overall}")

            submitted_at = (start + timedelta(minutes=8)).isoformat(timespec="seconds")
            if status in ("pending_review", "confirmed"):
                vmodel.mark_submitted(db, verification_id, at=submitted_at,
                                      by=operator["id"], version_no=2)
                vmodel.insert_version(
                    db, version_id=new_id(), verification_id=verification_id,
                    version_no=2, change_type="submit", changed_at=submitted_at,
                    changed_by=operator["id"],
                    before_value="status=draft",
                    after_value="status=pending_review")
                audit_record(
                    db, action="submit", actor=operator, target_type="verification",
                    target_id=verification_id,
                    detail=f"提交复核：{record_no}")

            if status == "confirmed":
                reviewed_at = (start + timedelta(minutes=45)).isoformat(timespec="seconds")
                vmodel.mark_confirmed(db, verification_id, at=reviewed_at,
                                      by=reviewer["id"], version_no=3)
                vmodel.insert_version(
                    db, version_id=new_id(), verification_id=verification_id,
                    version_no=3, change_type="confirm", changed_at=reviewed_at,
                    changed_by=reviewer["id"],
                    before_value="status=pending_review",
                    after_value="status=confirmed")
                audit_record(
                    db, action="review", actor=reviewer, target_type="verification",
                    target_id=verification_id,
                    detail=f"复核确认并锁定：{record_no}")

            audit_record(
                db, action="import", actor=operator, target_type="verification",
                target_id=verification_id,
                after={"record_no": record_no, "balance": serial,
                       "overall": overall},
                detail=f"演示数据：{record_no}")
            created += 1

        # 台账变更也留一条审计，审计页看起来才完整
        for serial, *_ in DEMO_BALANCES:
            audit_record(db, action="config_change",
                         actor={"login_name": "system", "role": "system"},
                         target_type="balance", target_id=serial,
                         detail=f"演示数据：登记天平 {serial}")
        for set_no, _ in DEMO_WEIGHT_SETS:
            audit_record(db, action="config_change",
                         actor={"login_name": "system", "role": "system"},
                         target_type="weight_set", target_id=set_no,
                         detail=f"演示数据：登记砝码套装 {set_no}")

    return {"skipped": False, "records": created,
            "pending": sum(1 for r in RECORDS if r[4] == "pending_review"),
            "confirmed": sum(1 for r in RECORDS if r[4] == "confirmed")}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="写入演示账户与台账（默认不写校验记录）")
    parser.add_argument("--db", default=None, help=f"数据库文件（默认 {default_db_path()}）")
    parser.add_argument("--with-records", action="store_true",
                        help="仅供自动化测试：额外写入 9 条合成记录")
    args = parser.parse_args(argv)

    database = connect(args.db)
    try:
        bootstrap(database)
        result = seed_database(database, with_records=args.with_records)
    except DatabaseError as exc:
        print(f"写入失败：{exc}", file=sys.stderr)
        return 2
    finally:
        database.close()

    if result["skipped"]:
        print(f"跳过：{result['reason']}。要重来请删除数据库文件后重启服务。")
        return 0

    if not args.with_records:
        print(f"已写入演示账户与台账；未写入校验记录。数据库：{database.path}")
    else:
        print(f"已写入 {result['records']} 条记录："
              f"待复核 {result['pending']} 条，已确认 {result['confirmed']} 条。")
    print(f"演示账户口令：{DEFAULT_PASSWORD}（liyi / lier / lisan / qiyi）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
