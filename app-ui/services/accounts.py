"""内置初始账户。

★ 本模块原来还包含人员管理（新增 / 修改 / 停用 / 重置密码，对应 FR-PER-01）。
  管理员那一页尚未纳入当前范围，已随页面一起移除；代码在
  ``app-ui/.backup-*`` 里留有完整副本，需要时取回即可。

  数据层的对应能力**仍然保留**（``models/accounts.py`` 的
  ``update_profile`` / ``set_status`` / ``set_password``），因为表结构没变。
"""

from __future__ import annotations

from db import SQLiteDatabase
from models import accounts as accounts_model

from . import audit
from .security import (
    DEFAULT_PASSWORD,
    SEED_ACCOUNTS,
    hash_password,
    verify_password,
)


def seed_initial_accounts(db: SQLiteDatabase) -> list[str]:
    """全新数据库时装好内置账户。

    ★ **只在库里一个账户都没有时才动手**，所以它是幂等的：
      - 服务每次启动都会调用，已初始化过的库什么都不做
      - 账户被改名或停用后重启**不会**被还原
      - 反过来，如果有人把账户全删了，重启会自动恢复出可登录的账户

    返回实际创建的登录名列表；不需要创建时返回空列表。
    """
    if accounts_model.count_users(db) > 0:
        return []

    credential = hash_password(DEFAULT_PASSWORD)
    created: list[str] = []

    with db.transaction():
        for login_name, display_name, role in SEED_ACCOUNTS:
            user_id = accounts_model.insert_user(
                db,
                login_name=login_name,
                display_name=display_name,
                role=role,
                created_by=None,
                must_change_pwd=False,        # 不强制改密，改由界面持续提示
                **credential,
            )
            created.append(login_name)
            audit.record(
                db, action="config_change", result="success",
                actor={"login_name": "system", "role": "system"},
                target_type="user_account", target_id=user_id,
                after={"login_name": login_name, "display_name": display_name,
                       "role": role},
                detail=f"系统初始化：内置账户 {login_name}",
            )

    return created


def is_using_default_password(db: SQLiteDatabase, user: dict) -> bool:
    """这个账户是否还在用公开的初始口令。

    用于在界面上持续提醒 —— 既然没有强制修改，
    那就必须让人一直看得见这个风险，而不是让它沉在文档里。
    """
    full = accounts_model.find_by_login(db, user.get("login_name", ""))
    if full is None:
        return False
    return verify_password(
        DEFAULT_PASSWORD,
        password_hash=full["password_hash"],
        password_salt=full["password_salt"],
        password_algo=full["password_algo"],
        password_iter=full["password_iter"],
    )
