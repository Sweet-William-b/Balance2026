"""初始化本机台账：三台天平 + 一整盒砝码。

用法::

    cd app-ui
    ..\\python\\python.exe -X utf8 -m db.init_ledger

初始值（与《电子天平日常校验记录表》的「天平清单」对齐）：

    F001 / DZTP170911C / 单量程 220 g / 0.1 mg / 使用 200、50、10 g
    F002 / SJS2605002 / 双量程 120 g + 40 g / 0.1 mg + 0.01 mg / 使用 100、20、2 g
    F003 / DZTP2609001 / 单量程 220 g / 0.1 mg / 使用 100、50、20 g

砝码套装 FM-5 是整盒：200 / 100 / 50 / 20 / 10 / 2 g。
每台天平固定使用其中 3 个，但整盒本身不削减。

★ 幂等：已存在的天平编号/套装号会跳过，不覆盖现场修改。
★ 现有库的字段补录用 ``db.align_balance_ledger``。
"""

from __future__ import annotations

import argparse
import sys

from db import DatabaseError, bootstrap, connect, default_db_path
from models import accounts as accounts_model
from models import balance as balance_model
from models import weights as weights_model
from services import accounts as accounts_service
from services import balances as balances_service

BALANCES = (
    {
        "code": "F001",
        "device": "DZTP170911C",
        "department": "化学室",
        "range_type": "single",
        "ranges": [{"maxValueG": 220.0, "divisionMg": 0.1, "tolerancePct": 0.05}],
        "used": [200.0, 50.0, 10.0],
        "note": "依据天平清单示例；使用 200/50/10 g",
    },
    {
        "code": "F002",
        "device": "SJS2605002",
        "department": "化学室",
        "range_type": "dual",
        "ranges": [
            {"maxValueG": 120.0, "divisionMg": 0.1, "tolerancePct": 0.05},
            {"maxValueG": 40.0, "divisionMg": 0.01, "tolerancePct": 0.05},
        ],
        "used": [100.0, 20.0, 2.0],
        "note": "依据天平清单示例；使用 100/20/2 g",
    },
    {
        "code": "F003",
        "device": "DZTP2609001",
        "department": "化学室",
        "range_type": "single",
        "ranges": [{"maxValueG": 220.0, "divisionMg": 0.1, "tolerancePct": 0.05}],
        "used": [100.0, 50.0, 20.0],
        "note": "第三条天平；设备号与使用组合为初始示例",
    },
)
WEIGHT_SET_NO = "FM-5"
WEIGHT_NOMINALS = [200.0, 100.0, 50.0, 20.0, 10.0, 2.0]


def ensure_weight_set(db, actor) -> dict:
    row = weights_model.find_by_set_no(db, WEIGHT_SET_NO)
    if row is not None:
        existing = {round(float(item["nominal_g"]), 6)
                    for item in weights_model.items_of(db, row["id"])}
        missing = [value for value in WEIGHT_NOMINALS
                   if round(float(value), 6) not in existing]
        if missing:
            for nominal in missing:
                weights_model.insert_item(
                    db, set_id=row["id"], nominal_g=nominal)
            weights_model.update_set(
                db, row["id"],
                note="整盒砝码；每台天平固定使用其中 3 个",
                updated_by=(actor or {}).get("id"))
        return row
    return balances_service.create_weight_set(
        db,
        actor=actor,
        set_no=WEIGHT_SET_NO,
        nominals=list(WEIGHT_NOMINALS),
        note="整盒砝码；每台天平固定使用其中 3 个",
    )


def init_ledger(db) -> dict:
    accounts_service.seed_initial_accounts(db)
    actor = accounts_model.find_by_login(db, "reviewer")
    weight_set = ensure_weight_set(db, actor)
    created_balances = []
    skipped_balances = []

    for item in BALANCES:
        code = item["code"]
        if balance_model.find_by_serial(db, code) is not None:
            skipped_balances.append(code)
            continue
        balances_service.create_balance(
            db,
            actor=actor,
            serial_no=code,
            device_serial=item["device"],
            internal_calibration_method="manual",
            default_weight_set_id=weight_set["id"],
            used_nominals=item["used"],
            model=None,
            department=item["department"],
            range_type=item["range_type"],
            rule_version="初始台账 · V1.0",
            note=item["note"],
            ranges=[dict(value) for value in item["ranges"]],
        )
        created_balances.append(code)

    return {
        "created_balances": created_balances,
        "skipped_balances": skipped_balances,
        "created_weight_set": False,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="初始化天平与砝码台账")
    parser.add_argument("--db", default=None,
                        help=f"数据库文件（默认 {default_db_path()}）")
    args = parser.parse_args(argv)

    database = connect(args.db)
    try:
        bootstrap(database)
        result = init_ledger(database)
    except DatabaseError as exc:
        print(f"初始化失败：{exc}", file=sys.stderr)
        return 2
    finally:
        database.close()

    print(f"数据库：{database.path}")
    if result["created_balances"]:
        print(f"新增天平：{', '.join(result['created_balances'])}")
    if result["skipped_balances"]:
        print(f"已存在跳过：{', '.join(result['skipped_balances'])}")
    print(f"砝码套装：{WEIGHT_SET_NO}（整盒 "
          f"{', '.join(str(int(v)) for v in WEIGHT_NOMINALS)} g）")
    print("容差：±0.05%；固定使用三点已按初始示例设置")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
