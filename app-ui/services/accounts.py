"""内置初始账户与人员管理。

两块内容：

1. **初始账户播种**（``seed_initial_accounts``）—— 全新库里装好三个角色的账户
2. **人员管理**（FR-PER-01）—— 新增 / 修改 / 停用 / 重置口令

★ 这里的都是**业务规则**，不是数据规则：
    - 不能停用自己
    - 不能把最后一个在用的管理员停用或降级
    - 停用或重置口令必须立刻吊销该账户的会话
    - 每一次变更都写审计（``config_change``）

★ 账户**只停用、不删除**（FR-PER-01：停用后历史记录中的人员信息仍可追溯）。
   所以本模块里没有删除函数。
"""

from __future__ import annotations

from db import SQLiteDatabase
from models import accounts as accounts_model

from . import audit
from .auth import public_user
from .errors import ConflictError, NotFoundError, ValidationError
from .security import (
    DEFAULT_PASSWORD,
    ROLE_LABELS,
    SEED_ACCOUNTS,
    SEED_EMPLOYEE_NOS,
    hash_password,
    is_valid_role,
    validate_display_name,
    validate_employee_no,
    validate_login_name,
    validate_password,
    verify_password,
)


# --------------------------------------------------------------------------- #
# 初始账户
# --------------------------------------------------------------------------- #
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
            employee_no = SEED_EMPLOYEE_NOS.get(login_name)
            user_id = accounts_model.insert_user(
                db,
                login_name=login_name,
                display_name=display_name,
                employee_no=employee_no,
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


# --------------------------------------------------------------------------- #
# 人员管理（FR-PER-01）
# --------------------------------------------------------------------------- #
def list_users(db: SQLiteDatabase) -> list[dict]:
    """全部账户（不含任何密码字段），管理员在前。"""
    return [public_user(row) for row in accounts_model.list_users(db)]


def _require(db: SQLiteDatabase, user_id: str) -> dict:
    row = accounts_model.find_by_id(db, user_id)
    if row is None:
        raise NotFoundError("账户不存在")
    return row


def _snapshot(row: dict) -> dict:
    """审计用的前后值。"""
    return {
        "login_name": row.get("login_name"),
        "display_name": row.get("display_name"),
        "employee_no": row.get("employee_no"),
        "role": row.get("role"),
        "status": row.get("status"),
    }


def create_user(
    db: SQLiteDatabase,
    *,
    actor: dict | None,
    login_name: str,
    display_name: str,
    role: str,
    password: str,
    employee_no: str | None = None,
    client_ip: str | None = None,
) -> dict:
    """新增账户。登录名唯一，口令按统一规则校验。"""
    login_name = validate_login_name(login_name)
    display_name = validate_display_name(display_name)
    if not is_valid_role(role):
        raise ValidationError(f"角色不合法：{role}")
    if accounts_model.find_by_login(db, login_name) is not None:
        raise ConflictError(f"登录名 {login_name} 已存在")
    employee_no = validate_employee_no(employee_no)
    if employee_no and accounts_model.find_by_employee_no(db, employee_no):
        raise ConflictError(f"人员编号 {employee_no} 已存在")
    validate_password(password, login_name=login_name)

    with db.transaction():
        user_id = accounts_model.insert_user(
            db,
            login_name=login_name,
            display_name=display_name,
            employee_no=employee_no,
            role=role,
            created_by=(actor or {}).get("id"),
            must_change_pwd=False,
            **hash_password(password),
        )
        audit.record(
            db, action="config_change", actor=actor,
            target_type="user_account", target_id=user_id,
            after={"login_name": login_name, "display_name": display_name,
                   "employee_no": employee_no, "role": role, "status": "active"},
            detail=f"新增账户 {login_name}（{ROLE_LABELS.get(role, role)}）",
            client_ip=client_ip,
        )

    return public_user(_require(db, user_id)) or {}


def update_user(
    db: SQLiteDatabase,
    *,
    actor: dict | None,
    user_id: str,
    display_name: str | None = None,
    role: str | None = None,
    employee_no: str | None = None,
    client_ip: str | None = None,
) -> dict:
    """改姓名/角色/人员编号。"""
    row = _require(db, user_id)
    before = _snapshot(row)

    if display_name is not None:
        display_name = validate_display_name(display_name)

    if employee_no is not None:
        employee_no = validate_employee_no(employee_no)
        if employee_no:
            duplicate = accounts_model.find_by_employee_no(db, employee_no)
            if duplicate and duplicate["id"] != user_id:
                raise ConflictError(f"人员编号 {employee_no} 已存在")

    if role is not None:
        if not is_valid_role(role):
            raise ValidationError(f"角色不合法：{role}")
        if role != row["role"]:
            if user_id == (actor or {}).get("id"):
                raise ConflictError("不能修改自己的角色，请让另一位管理员操作")
            if (row["role"] == "admin" and row["status"] == "active"
                    and accounts_model.count_active_admins(db) <= 1):
                raise ConflictError("系统至少要保留一个在用的系统管理员")

    with db.transaction():
        accounts_model.update_profile(
            db, user_id, display_name=display_name, role=role,
            employee_no=employee_no,
            updated_by=(actor or {}).get("id"))
        after = _snapshot(_require(db, user_id))
        if after != before:
            audit.record(
                db, action="config_change", actor=actor,
                target_type="user_account", target_id=user_id,
                before=before, after=after,
                detail="修改账户资料", client_ip=client_ip,
            )

    return public_user(_require(db, user_id)) or {}


def set_user_active(
    db: SQLiteDatabase,
    *,
    actor: dict | None,
    user_id: str,
    active: bool,
    client_ip: str | None = None,
) -> dict:
    """启用 / 停用账户。停用会立即吊销该账户的全部会话。"""
    row = _require(db, user_id)
    active = bool(active)
    wanted = "active" if active else "disabled"
    if row["status"] == wanted:
        return public_user(row) or {}          # 幂等

    before = _snapshot(row)

    if not active:
        if user_id == (actor or {}).get("id"):
            raise ConflictError("不能停用自己的账户")
        if (row["role"] == "admin"
                and accounts_model.count_active_admins(db) <= 1):
            raise ConflictError("系统至少要保留一个在用的系统管理员")

    with db.transaction():
        accounts_model.set_status(
            db, user_id, active=active, changed_by=(actor or {}).get("id"))
        if not active:
            # ★ 只改状态是不够的：他手上的旧会话必须立刻失效
            accounts_model.revoke_sessions_of_user(db, user_id)
        audit.record(
            db, action="config_change", actor=actor,
            target_type="user_account", target_id=user_id,
            before=before, after=_snapshot(_require(db, user_id)),
            detail="启用账户" if active else "停用账户（该账户会话已失效）",
            client_ip=client_ip,
        )

    return public_user(_require(db, user_id)) or {}


def reset_user_password(
    db: SQLiteDatabase,
    *,
    actor: dict | None,
    user_id: str,
    new_password: str,
    client_ip: str | None = None,
) -> dict:
    """管理员重置某账户的口令。

    ★ 重置后吊销该账户全部会话 —— 否则"口令改了但对方还登着"没有任何意义。
      重置自己的口令也会把自己踢下线，前端据此跳回登录页。
    """
    row = _require(db, user_id)
    validate_password(new_password, login_name=row["login_name"])

    with db.transaction():
        accounts_model.set_password(
            db, user_id,
            updated_by=(actor or {}).get("id"),
            must_change_pwd=False,
            **hash_password(new_password),
        )
        accounts_model.revoke_sessions_of_user(db, user_id)
        audit.record(
            db, action="config_change", actor=actor,
            target_type="user_account", target_id=user_id,
            detail=f"重置账户 {row['login_name']} 的口令（该账户会话已失效）",
            client_ip=client_ip,
        )

    return public_user(_require(db, user_id)) or {}
