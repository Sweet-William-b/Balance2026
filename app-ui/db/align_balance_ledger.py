"""把现有 F001–F003 / FM-5 补齐为新的天平台账字段。

用于已经运行过 ``db.init_ledger`` 的库：
- FM-5 整盒增加 200 g（F001 的 200/50/10 需要它）；
- F001/F002/F003 补设备唯一号、内部校正方式、默认套装、固定使用三点；
- 容差统一为 ±0.05%；
- 历史记录/快照不动。

用法::

    cd app-ui
    ..\\python\\python.exe -X utf8 -m db.align_balance_ledger
"""

from __future__ import annotations

from db import DatabaseError, bootstrap, connect, default_db_path
from models import accounts as accounts_model
from models import balance as balance_model
from models import weights as weights_model
from services import balances as balances_service
from db.init_ledger import BALANCES, WEIGHT_NOMINALS, WEIGHT_SET_NO


def align(db) -> dict:
    actor = accounts_model.find_by_login(db, "reviewer")
    set_row = weights_model.find_by_set_no(db, WEIGHT_SET_NO)
    if set_row is None:
        set_row = balances_service.create_weight_set(
            db, actor=actor, set_no=WEIGHT_SET_NO,
            nominals=list(WEIGHT_NOMINALS),
            note="整盒砝码；每台天平固定使用其中 3 个")

    existing = [round(float(item["nominal_g"]), 6)
                for item in weights_model.items_of(db, set_row["id"])]
    missing = [value for value in WEIGHT_NOMINALS
               if round(float(value), 6) not in existing]
    if missing:
        for nominal in missing:
            weights_model.insert_item(
                db, set_id=set_row["id"], nominal_g=nominal)
        weights_model.update_set(
            db, set_row["id"], note="整盒砝码；每台天平固定使用其中 3 个",
            updated_by=actor["id"] if actor else None)
        set_row = weights_model.find_by_set_no(db, WEIGHT_SET_NO)

    updated = []
    for item in BALANCES:
        row = balance_model.find_by_serial(db, item["code"])
        if row is None:
            balances_service.create_balance(
                db, actor=actor, serial_no=item["code"],
                device_serial=item["device"],
                internal_calibration_method="manual",
                default_weight_set_id=set_row["id"],
                used_nominals=item["used"],
                department=item["department"],
                range_type=item["range_type"],
                rule_version="初始台账 · V1.0",
                note=item["note"],
                ranges=[dict(value) for value in item["ranges"]])
        else:
            balances_service.update_balance(
                db, actor=actor, balance_id=row["id"],
                device_serial=item["device"],
                internal_calibration_method="manual",
                default_weight_set_id=set_row["id"],
                used_nominals=item["used"],
                department=item["department"],
                range_type=item["range_type"],
                ranges=[dict(value) for value in item["ranges"]])
        updated.append(item["code"])

    return {"updated": updated, "set": set_row["set_no"]}


def main(argv=None) -> int:
    database = connect(argv[0] if argv else default_db_path())
    try:
        bootstrap(database)
        result = align(database)
    except DatabaseError as exc:
        print(f"补齐失败：{exc}")
        return 2
    finally:
        database.close()
    print(f"已补齐：{', '.join(result['updated'])}")
    print(f"砝码套装：{result['set']}（整盒 {', '.join(str(int(v)) for v in WEIGHT_NOMINALS)} g）")
    print("容差：±0.05%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
