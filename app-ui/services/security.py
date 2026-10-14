"""密码、角色权限矩阵、左侧目录结构。

★ 这个模块是**纯逻辑**，不碰数据库、不碰 HTTP。所以它可以被完整单测。

三个角色的功能边界来自 SRS 2.3 的权限表，以及 2026-10-12 确认的 8 项决策：

    系统管理员   默认进「系统配置 › 人员与权限」；**看不到任何业务数据**
    校验人员     默认进「校验工作台 › 工作台概览」
    复核确认人员 默认进「复核中心 › 待复核记录」

★ FR-AUTH-02 的硬要求：
   「所有业务角色展示**一致的左侧目录结构**」「**无权限入口保留固定位置并标明不可用**」
   所以 :func:`build_menu` 返回的是**完整菜单**，每个条目带 ``enabled`` 标记，
   **绝不按角色裁剪**。
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
from typing import Any

from .errors import ValidationError

# --------------------------------------------------------------------------- #
# 密码
# --------------------------------------------------------------------------- #
#: 哈希算法标识。存进 user_account.password_algo，将来换算法时靠它区分。
PASSWORD_ALGO = "pbkdf2_sha256"

#: PBKDF2 迭代次数。按当前硬件约 0.1 秒一次，足以拖垮离线爆破，
#: 又不会让登录明显变慢。换代时提高此值即可（旧密码靠 password_iter 字段仍可校验）。
PASSWORD_ITERATIONS = 200_000

#: 盐长度（字节）
SALT_BYTES = 16

#: 密码最短长度
MIN_PASSWORD_LENGTH = 8


def hash_password(
    password: str,
    *,
    iterations: int = PASSWORD_ITERATIONS,
    salt: bytes | None = None,
) -> dict[str, Any]:
    """生成密码哈希。返回可直接写进 user_account 的四个字段。"""
    if not password:
        raise ValidationError("密码不能为空")
    salt = salt or os.urandom(SALT_BYTES)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, iterations)
    return {
        "password_hash": digest.hex(),
        "password_salt": salt.hex(),
        "password_algo": PASSWORD_ALGO,
        "password_iter": iterations,
    }


def verify_password(
    password: str,
    *,
    password_hash: str,
    password_salt: str,
    password_algo: str,
    password_iter: int,
) -> bool:
    """校验密码。用 :func:`hmac.compare_digest` 做定长比较，避免计时侧信道。"""
    if password_algo != PASSWORD_ALGO:
        return False
    try:
        salt = bytes.fromhex(password_salt)
        iterations = int(password_iter)
    except (TypeError, ValueError):
        return False
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(digest.hex(), password_hash or "")


def validate_login_name(login_name: str) -> str:
    """登录名规则：3~32 位，字母数字下划线点，必须以字母开头。"""
    login_name = (login_name or "").strip()
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.]{2,31}", login_name):
        raise ValidationError(
            "登录名需为 3~32 位，以字母开头，只能包含字母、数字、下划线、小数点")
    return login_name


def validate_display_name(display_name: str) -> str:
    display_name = (display_name or "").strip()
    if not 1 <= len(display_name) <= 64:
        raise ValidationError("姓名需为 1~64 个字符")
    return display_name


#: 口令规则的中文说明。**前端也显示这一份**，避免规则只藏在错误信息里。
PASSWORD_RULE_TEXT = "至少 8 位，需同时包含字母和数字，且不能与登录名相同"


def password_problems(password: str, *, login_name: str = "") -> list[str]:
    """列出密码**所有**不满足的条件。返回空列表表示通过。

    ★ 一次性列全，而不是抛出第一条就停。
      原来一次只报一条，实测让人连试了 18 次才通过 —— 规则本身没问题，
      问题是没人提前告诉用户规则是什么。
    """
    if not isinstance(password, str) or not password:
        return ["密码不能为空"]

    problems: list[str] = []
    if len(password) < MIN_PASSWORD_LENGTH:
        problems.append(f"至少 {MIN_PASSWORD_LENGTH} 位（当前 {len(password)} 位）")
    if password.isdigit() or password.isalpha():
        problems.append("需同时包含字母和数字")
    if login_name and password.lower() == login_name.lower():
        problems.append("不能与登录名相同")
    return problems


def validate_password(password: str, *, login_name: str = "") -> str:
    """口令强度校验：不满足就抛出，错误信息里列出**全部**不满足项。"""
    problems = password_problems(password, login_name=login_name)
    if problems:
        raise ValidationError("密码不符合要求：" + "；".join(problems))
    return password


def new_session_token() -> str:
    """会话令牌：32 字节随机数的十六进制（64 位字符）。"""
    return secrets.token_hex(32)


# --------------------------------------------------------------------------- #
# 角色
# --------------------------------------------------------------------------- #
ROLE_ORDER = ("admin", "operator", "reviewer")

ROLE_LABELS = {
    "admin": "系统管理员",
    "operator": "校验人员",
    "reviewer": "复核确认人员",
}


def is_valid_role(role: str) -> bool:
    return role in ROLE_ORDER


# --------------------------------------------------------------------------- #
# 内置初始账户
# --------------------------------------------------------------------------- #
#: 交付时装好的账户：(登录名, 姓名, 角色)
#:
#: ★ 目前只内置**校验人员**。
#:   管理员和复核确认人员的页面尚未实现，先不建这两个账户 ——
#:   建了也没有地方用，反而让人以为系统已经完整。
#:   角色的定义、权限矩阵、菜单结构**都还在**（services/security.py 下半部分），
#:   等 P5/P6 那两期页面做出来时，往这里加回两行即可。
#:
#: 姓名字段会出现在正式校验记录上，所以内置的先用角色名占位，
#: **客户拿到后应当改成真人姓名**。
SEED_ACCOUNTS: tuple[tuple[str, str, str], ...] = (
    ("operator", "校验人员", "operator"),
)

#: 三个内置账户的统一初始口令。
#:
#: ⚠️ **这是公开的** —— 写在交付文档里，任何拿到产品的人都知道。
#: 因此它只适合"装完先能进去"这个用途，**装完必须立刻改**。
#: 系统不会强制修改，但会在界面上持续提示，直到改掉为止。
DEFAULT_PASSWORD = "Balance2026"


# --------------------------------------------------------------------------- #
# 权限：角色 × 操作
# --------------------------------------------------------------------------- #
#: 操作级权限。菜单项用角色直接判定，这里是给 API 权限门用的。
PERMISSIONS: dict[str, frozenset[str]] = {
    "admin": frozenset({
        "session.view",
        "user.view", "user.create", "user.edit", "user.disable", "user.reset_password",
        "audit.view",
        "backup.run",
    }),
    "operator": frozenset({
        "session.view",
        "verification.create", "verification.edit_own", "verification.submit",
        "verification.view_own",
        "correction.request",
    }),
    "reviewer": frozenset({
        "session.view",
        "verification.view_all", "verification.confirm", "verification.reject",
        "correction.approve",
        "balance.manage", "weight_set.manage",
        "record.query", "record.trend", "record.export_pdf",
    }),
}


def permissions_for(role: str) -> frozenset[str]:
    return PERMISSIONS.get(role, frozenset())


def has_permission(role: str, permission: str) -> bool:
    return permission in permissions_for(role)


# --------------------------------------------------------------------------- #
# 左侧目录（三组固定结构，所有角色完全一致）
# --------------------------------------------------------------------------- #
#: ★ 分组、顺序、条目对所有角色**完全相同**。
#:   ``roles`` 只决定该条目的 ``enabled``，不决定它出不出现。
MENU_GROUPS: tuple[dict[str, Any], ...] = (
    {
        "key": "workbench",
        "label": "校验工作台",
        "items": (
            {"key": "workbench.overview", "label": "工作台概览", "route": "#/workbench/overview",
             "roles": ("operator",)},
            {"key": "workbench.new", "label": "新建校验", "route": "#/workbench/new",
             "roles": ("operator",)},
            {"key": "workbench.mine", "label": "我的记录", "route": "#/workbench/mine",
             "roles": ("operator",)},
        ),
    },
    {
        "key": "review",
        "label": "复核中心",
        "items": (
            {"key": "review.pending", "label": "待复核记录", "route": "#/review/pending",
             "roles": ("reviewer",)},
            {"key": "review.all", "label": "全部记录", "route": "#/review/all",
             "roles": ("reviewer",)},
            {"key": "review.trend", "label": "历史趋势", "route": "#/review/trend",
             "roles": ("reviewer",)},
        ),
    },
    {
        "key": "config",
        "label": "系统配置",
        "items": (
            {"key": "config.balance", "label": "天平清单", "route": "#/config/balance",
             "roles": ("reviewer",)},
            {"key": "config.users", "label": "人员与权限", "route": "#/config/users",
             "roles": ("admin",)},
            {"key": "config.audit", "label": "审计日志", "route": "#/config/audit",
             "roles": ("admin",)},
            {"key": "config.backup", "label": "备份与恢复", "route": "#/config/backup",
             "roles": ("admin",)},
        ),
    },
)

#: 各角色登录后的默认入口（2026-10-12 确认）
LANDING: dict[str, str] = {
    "admin": "config.users",
    "operator": "workbench.overview",
    "reviewer": "review.pending",
}

#: 条目 key → route 的索引，供 landing 换算用
_ROUTE_BY_KEY = {
    item["key"]: item["route"]
    for group in MENU_GROUPS for item in group["items"]
}


def landing_route(role: str) -> str:
    """角色登录后应当跳转到的路由。"""
    return _ROUTE_BY_KEY.get(LANDING.get(role, ""), "#/")


def build_menu(role: str) -> list[dict[str, Any]]:
    """构造**完整**的左侧目录，无权限条目带 ``enabled: false``。

    ★ 绝不按角色过滤条目 —— 这是 FR-AUTH-02 的明确要求。
    """
    groups: list[dict[str, Any]] = []
    for group in MENU_GROUPS:
        items = []
        for item in group["items"]:
            items.append({
                "key": item["key"],
                "label": item["label"],
                "route": item["route"],
                "enabled": role in item["roles"],
                "isLanding": LANDING.get(role) == item["key"],
            })
        groups.append({
            "key": group["key"],
            "label": group["label"],
            "items": items,
        })
    return groups


def role_label(role: str) -> str:
    return ROLE_LABELS.get(role, role)
