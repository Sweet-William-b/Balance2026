"""管理员只读审计查询与离线归档；凭据不进入返回内容。"""
import json
from db import now_iso
from models import audit as model
from .record_query import page_args, dates
from .errors import NotFoundError, ValidationError


def redact(value):
    if isinstance(value, dict):
        return {k:("[已隐去]" if any(word in k.lower() for word in ("password", "token", "cookie", "secret")) else redact(v)) for k,v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


def public(row):
    row = dict(row)
    # audit.view 不授予任何业务查看权限。仅允许管理员职责内的对象展示详情；
    # 未知/新增对象默认收敛，避免嵌套 JSON、自由备注、文件路径绕过记录接口。
    restricted = row.get("target_type") not in ("user_account", "session", "api", "audit_log")
    row["contentRestricted"] = restricted
    if restricted:
        row["detail"] = "业务内容已按权限隐去；保留动作、结果、对象与前后状态供追溯"
    for key in ("before_value", "after_value"):
        if row.get(key):
            try:
                value = json.loads(row[key])
                if restricted:
                    # 仅投影受控枚举/整数，绝不透传任意字符串和嵌套业务对象。
                    summary = {"content":"[已隐去]"}
                    if isinstance(value, dict):
                        status = value.get("status")
                        if isinstance(status, str) and status in ("draft", "pending_review", "rejected", "confirmed", "active", "disabled", "running", "done", "failed", "interrupted"):
                            summary["status"] = status
                        for name in ("version", "version_no", "config_version"):
                            if type(value.get(name)) is int:
                                summary[name] = value[name]
                    value = summary
                row[key] = json.dumps(redact(value), ensure_ascii=False, indent=2)
            except (ValueError, TypeError):
                row[key] = "[无法解析的历史内容]"
    return row


def condition(request):
    start, end = dates(request); parts, args = [], []
    for key, col, allowed in (("actor", "actor_login", None), ("action", "action", model.ACTIONS),
                               ("result", "result", model.RESULTS), ("targetType", "target_type", None)):
        value = request.q(key)
        if value:
            if len(value) > 128 or (allowed and value not in allowed):
                raise ValidationError("审计筛选条件无效")
            parts.append(col+"=?"); args.append(value)
    if start:
        parts.append("occurred_at>=?"); args.append(start+"T00:00:00.000+08:00")
    if end:
        parts.append("occurred_at<=?"); args.append(end+"T23:59:59.999+08:00")
    target = request.q("target")
    if target:
        if len(target) > 128:
            raise ValidationError("对象编号过长")
        parts.append("target_id LIKE ? ESCAPE '\\'")
        args.append("%"+target.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")+"%")
    return (" WHERE "+" AND ".join(parts) if parts else ""), args


def listing(request):
    page, size = page_args(request); where, args = condition(request)
    total = int(request.db.scalar("SELECT COUNT(*) FROM audit_log"+where, args))
    page = min(page, max(1, (total+size-1)//size))
    rows = request.db.query("SELECT * FROM audit_log"+where+" ORDER BY occurred_at DESC,id DESC LIMIT ? OFFSET ?", tuple(args)+(size,(page-1)*size))
    return dict(entries=[public(row) for row in rows],total=total,page=page,pageSize=size)


def options(db):
    return dict(actors=[r["actor_login"] for r in db.query("SELECT DISTINCT actor_login FROM audit_log WHERE actor_login IS NOT NULL ORDER BY actor_login")],
        targetTypes=[r["target_type"] for r in db.query("SELECT DISTINCT target_type FROM audit_log WHERE target_type IS NOT NULL ORDER BY target_type")],
        actions=model.ACTIONS, results=model.RESULTS)


def detail(db, ident):
    row = db.query_one("SELECT * FROM audit_log WHERE id=?", (ident,))
    if not row:
        raise NotFoundError("审计条目不存在")
    return public(row)


def archive(request):
    where, args = condition(request)
    rows = request.db.query("SELECT * FROM audit_log"+where+" ORDER BY occurred_at,id", args)
    # 归档完整筛选结果，不受界面当前分页影响。
    return json.dumps(dict(formatVersion="EBVA-AUDIT-1.0",exportedAt=now_iso(),count=len(rows),
                           filters=request.query,entries=[public(row) for row in rows]),ensure_ascii=False,indent=2).encode("utf-8")
