"""初始账户、人员维护与管理员密码重置。"""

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
from . import security, auth
from .errors import ValidationError, ConflictError, NotFoundError
from db import DatabaseError
import re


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


def list_people(db):
    return [auth.public_user(u) for u in accounts_model.list_users(db)]


def save_person(db, actor, data, user_id=None):
    before = accounts_model.find_by_id(db, user_id) if user_id else None
    if user_id and not before:
        raise NotFoundError("人员不存在")
    name = security.validate_display_name(data.get("displayName", ""))
    role = data.get("role", "operator")
    status = data.get("status", "active")
    if role not in security.ROLE_ORDER or status not in ("active", "disabled"):
        raise ValidationError("角色或账户状态无效")
    code = str(data.get("employeeCode") or "").strip().upper() or None
    if code and not re.fullmatch(r"[A-Z][A-Z0-9_-]{1,31}", code):
        raise ValidationError("工号需为 2～32 位字母、数字、下划线或连字符，以字母开头")
    department = str(data.get("department") or "").strip()[:64] or None
    try:
        with db.transaction():
            if before and before["role"] == "admin" and before["status"] == "active":
                if (role != "admin" or status != "active") and accounts_model.count_active_admins(db) <= 1:
                    raise ConflictError("不能停用或降级最后一个在用管理员")
            if before:
                accounts_model.update_profile(db, user_id, display_name=name, role=role, updated_by=actor["id"])
                accounts_model.set_status(db, user_id, active=status == "active", changed_by=actor["id"])
                if before["role"] != role or status == "disabled":
                    accounts_model.revoke_sessions_of_user(db, user_id)
            else:
                login = security.validate_login_name(data.get("loginName", ""))
                password = security.validate_password(data.get("password", ""), login_name=login)
                if accounts_model.find_by_login(db, login):
                    raise ConflictError("登录名已存在")
                user_id = accounts_model.insert_user(db, login_name=login, display_name=name, role=role,
                    created_by=actor["id"], **security.hash_password(password))
                accounts_model.set_status(db, user_id, active=status == "active", changed_by=actor["id"])
            accounts_model.set_details(db, user_id, code, department)
            after = accounts_model.find_by_id(db, user_id)
            audit.record(db, action="config_change", actor=actor, target_type="user_account", target_id=user_id,
                         before=before, after=after, detail="维护人员账户")
    except DatabaseError as exc:
        raise ConflictError("登录名或工号已被使用，请核对后重试") from exc
    return auth.public_user(after)


def bootstrap_admin(db, actor, data):
    """旧版仅有 operator 时，由已登录的本机用户显式建立首个管理员。"""
    with db.transaction():
        if accounts_model.count_admins(db):
            raise ConflictError("系统已有管理员，请联系管理员维护人员")
        return save_person(db, actor, {**data, "role": "admin", "status": "active"})


def reset_password(db, actor, user_id, data, *, client_ip=None):
    """由管理员显式重置；不记录口令，撤销目标账户的所有会话。"""
    if data.get("resetConfirmed") is not True:
        raise ValidationError("请确认重置该账户密码及撤销旧会话")
    with db.transaction():
        user = accounts_model.find_by_id(db, user_id)
        if not user:
            raise NotFoundError("人员不存在")
        password = security.validate_password(data.get("newPassword"), login_name=user["login_name"])
        if data.get("confirmPassword") != password:
            raise ValidationError("两次输入的新密码不一致")
        accounts_model.set_password(db, user_id, updated_by=actor["id"], must_change_pwd=True,
                                    **security.hash_password(password))
        accounts_model.revoke_sessions_of_user(db, user_id)
        audit.record(db, action="config_change", actor=actor, target_type="user_account", target_id=user_id,
                     detail="管理员重置账户密码，全部旧会话已失效", client_ip=client_ip)
        return auth.public_user(accounts_model.find_by_id(db, user_id))
