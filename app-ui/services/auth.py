"""登录、会话、首次初始化。

★ 这里管"能不能进来"，不管"进来后能做什么"（那是 services/permissions.py）。
★ 不碰 HTTP —— 异常由 API 层转成响应，所以本模块可以完整单测。
"""

from __future__ import annotations

from datetime import timedelta

from db import SQLiteDatabase, now, now_iso, parse_iso, to_iso
from models import accounts as accounts_model

from . import audit
from .errors import AuthError, ConflictError, NotFoundError
from .security import (
    hash_password,
    new_session_token,
    role_label,
    validate_display_name,
    validate_login_name,
    validate_password,
    verify_password,
)

#: 会话有效期（小时）。一期按一个班次设计，超过就要重新登录。
SESSION_HOURS = 12

#: 密码字段——对外返回用户信息时必须剔除
_SECRET_FIELDS = ("password_hash", "password_salt", "password_algo", "password_iter")


def public_user(row: dict | None) -> dict | None:
    """把账户行转成可以安全返回给前端的形状（**剔除密码字段**）。"""
    if row is None:
        return None
    clean = {k: v for k, v in row.items() if k not in _SECRET_FIELDS}
    clean["role_label"] = role_label(clean.get("role", ""))
    clean["active"] = clean.get("status") == "active"
    return clean


# --------------------------------------------------------------------------- #
# 首次初始化
# --------------------------------------------------------------------------- #
def setup_required(db: SQLiteDatabase) -> bool:
    """系统是否还没初始化（一个账户都没有）。"""
    return accounts_model.count_users(db) == 0


def create_first_admin(
    db: SQLiteDatabase,
    *,
    login_name: str,
    display_name: str,
    password: str,
    client_ip: str | None = None,
) -> dict:
    """创建第一个系统管理员。

    ★ 只能调用一次：库里有任何账户之后再调就抛 :class:`ConflictError`。
      这是防止"内网里有人抢先建号"的最后一道保险
      （第一道是 API 层限制只允许本机访问，见 api/auth_api.py）。
    """
    if not setup_required(db):
        raise ConflictError("系统已经初始化过了，请直接登录")

    login_name = validate_login_name(login_name)
    display_name = validate_display_name(display_name)
    validate_password(password, login_name=login_name)

    from .security import hash_password as _hash  # 保持导入集中

    with db.transaction():
        user_id = accounts_model.insert_user(
            db,
            login_name=login_name,
            display_name=display_name,
            role="admin",
            created_by=None,
            must_change_pwd=False,
            **_hash(password),
        )
        audit.record(
            db,
            action="config_change",
            actor={"id": user_id, "login_name": login_name, "role": "admin"},
            target_type="user_account",
            target_id=user_id,
            after={"login_name": login_name, "display_name": display_name,
                   "role": "admin", "note": "系统初始化，创建第一个管理员"},
            detail="系统初始化",
            client_ip=client_ip,
        )

    return public_user(accounts_model.find_by_id(db, user_id)) or {}


# --------------------------------------------------------------------------- #
# 登录 / 退出
# --------------------------------------------------------------------------- #
def login(
    db: SQLiteDatabase,
    *,
    login_name: str,
    password: str,
    client_ip: str | None = None,
    user_agent: str | None = None,
) -> dict:
    """校验凭据并建立会话。成功返回 ``{token, user, expiresAt}``。

    失败一律抛 :class:`AuthError`，且**对外不区分"用户名不存在"和"密码错误"**
    —— 避免用登录接口探测账号是否存在。真实原因写在审计日志里。
    """
    login_name = (login_name or "").strip()
    anonymous = {"login_name": login_name}

    user = accounts_model.find_by_login(db, login_name) if login_name else None

    if user is None:
        audit.record(db, action="login", result="failed", actor=anonymous,
                     detail="登录名不存在", client_ip=client_ip)
        raise AuthError("登录名或密码不正确")

    if user["status"] != "active":
        audit.record(db, action="login", result="denied", actor=user,
                     detail="账户已停用", client_ip=client_ip)
        raise AuthError("该账户已停用，请联系系统管理员")

    if not verify_password(
        password,
        password_hash=user["password_hash"],
        password_salt=user["password_salt"],
        password_algo=user["password_algo"],
        password_iter=user["password_iter"],
    ):
        accounts_model.note_login(db, user["id"], success=False)
        audit.record(db, action="login", result="failed", actor=user,
                     detail=f"密码错误（累计失败 {int(user['failed_login_cnt']) + 1} 次）",
                     client_ip=client_ip)
        raise AuthError("登录名或密码不正确")

    token = new_session_token()
    issued = now()
    expires = issued + timedelta(hours=SESSION_HOURS)

    with db.transaction():
        accounts_model.purge_expired_sessions(db, now_iso())
        accounts_model.note_login(db, user["id"], success=True)
        accounts_model.insert_session(
            db,
            token=token,
            user_id=user["id"],
            issued_at=to_iso(issued),
            expires_at=to_iso(expires),
            client_ip=client_ip,
            user_agent=(user_agent or "")[:255] or None,
        )
        audit.record(db, action="login", actor=user, client_ip=client_ip,
                     detail="登录成功")

    fresh = accounts_model.find_by_id(db, user["id"]) or user
    return {"token": token, "user": public_user(fresh), "expiresAt": to_iso(expires)}


def logout(db: SQLiteDatabase, *, token: str, client_ip: str | None = None) -> None:
    """退出登录。会话不存在也不报错（幂等）。"""
    session = accounts_model.find_session(db, token)
    if session is None:
        return
    user = accounts_model.find_by_id(db, session["user_id"])
    with db.transaction():
        accounts_model.revoke_session(db, token)
        audit.record(db, action="login", actor=user, client_ip=client_ip,
                     target_type="session", target_id=token[:12],
                     detail="退出登录")


# --------------------------------------------------------------------------- #
# 会话解析（每个请求都会走这里）
# --------------------------------------------------------------------------- #
def resolve(db: SQLiteDatabase, token: str | None) -> dict | None:
    """校验会话令牌，返回 ``{session, user}``；无效返回 ``None``。

    四道检查，任何一道不过都算未登录：
      1. 令牌存在
      2. 未被吊销（可能是被管理员踢下线的）
      3. 未过期
      4. **账户仍然在用** —— 停用后即使旧会话还在也必须立刻失效
    """
    if not token:
        return None

    session = accounts_model.find_session(db, token)
    if session is None or session.get("revoked_at"):
        return None

    try:
        if parse_iso(session["expires_at"]) <= now():
            return None
    except (TypeError, ValueError):
        return None

    user = accounts_model.find_by_id(db, session["user_id"])
    if user is None or user.get("status") != "active":
        return None

    return {"session": session, "user": user}


def touch(db: SQLiteDatabase, token: str) -> None:
    """记录一次活跃时间。失败不影响请求。"""
    try:
        accounts_model.touch_session(db, token)
    except Exception:      # noqa: BLE001 - 活跃时间是尽力而为的
        pass


# --------------------------------------------------------------------------- #
# 修改自己的密码
# --------------------------------------------------------------------------- #
def change_own_password(
    db: SQLiteDatabase,
    *,
    user: dict,
    current_password: str,
    new_password: str,
    client_ip: str | None = None,
    current_token: str | None = None,
) -> None:
    """本人修改密码。必须验证旧密码。"""
    full = accounts_model.find_by_login(db, user["login_name"])
    if full is None:
        raise NotFoundError("账户不存在")

    if not verify_password(
        current_password,
        password_hash=full["password_hash"],
        password_salt=full["password_salt"],
        password_algo=full["password_algo"],
        password_iter=full["password_iter"],
    ):
        audit.record(db, action="config_change", result="failed", actor=user,
                     target_type="user_account", target_id=user["id"],
                     detail="修改密码时旧密码不正确", client_ip=client_ip)
        raise AuthError("当前密码不正确")

    validate_password(new_password, login_name=user["login_name"])

    with db.transaction():
        accounts_model.set_password(db, user["id"], updated_by=user["id"],
                                    must_change_pwd=False, **hash_password(new_password))
        # 改完密码把其它会话全部踢掉，只留当前这台
        accounts_model.revoke_sessions_of_user(db, user["id"], except_token=current_token)
        audit.record(db, action="config_change", actor=user, client_ip=client_ip,
                     target_type="user_account", target_id=user["id"],
                     detail="修改本人密码，其它设备上的会话已失效")
