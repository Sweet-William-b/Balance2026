"""把现有库的人员姓名/编号对齐到：李一 JY001、李二 JY002、齐一复核。

幂等；用于已经运行过旧版本、库里只有 admin/operator/reviewer 的现场。
"""

from __future__ import annotations

from db import DatabaseError, bootstrap, connect, default_db_path
from models import accounts as accounts_model
from services.security import DEFAULT_PASSWORD, hash_password

PEOPLE = (
    ("operator", "李一", "operator", "JY001"),
    ("operator2", "李二", "operator", "JY002"),
    ("reviewer", "齐一", "reviewer", None),
)


def align(db) -> list[str]:
    changed = []
    for login_name, display_name, role, employee_no in PEOPLE:
        row = accounts_model.find_by_login(db, login_name)
        if row is None:
            accounts_model.insert_user(
                db,
                login_name=login_name,
                display_name=display_name,
                employee_no=employee_no,
                role=role,
                created_by=None,
                must_change_pwd=False,
                **hash_password(DEFAULT_PASSWORD),
            )
            changed.append(f"新增 {login_name}")
            continue
        if (row.get("display_name") != display_name
                or row.get("employee_no") != employee_no
                or row.get("role") != role):
            accounts_model.update_profile(
                db, row["id"], display_name=display_name, role=role,
                employee_no=employee_no)
            changed.append(f"更新 {login_name}")
    return changed


def main(argv=None) -> int:
    database = connect(argv[0] if argv else default_db_path())
    try:
        bootstrap(database)
        changed = align(database)
    except DatabaseError as exc:
        print(f"对齐失败：{exc}")
        return 2
    finally:
        database.close()
    print("人员对齐完成：" + ("、".join(changed) if changed else "无变化"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
