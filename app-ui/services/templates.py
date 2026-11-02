"""记录模板：默认模板、结构化字段、版本快照与天平绑定。"""

from __future__ import annotations

import copy
import json
import time

from db import SQLiteDatabase
from models import templates as template_model
from models import balance as balance_model

from . import audit
from .errors import ConflictError, NotFoundError, ValidationError

SECTION_LABELS = {
    "base": "基本信息",
    "conditions": "使用前条件",
    "data": "测量数据",
    "conclusion": "结论与意见",
}

# (section, key, default label)
FIELD_DEFS = (
    ("base", "department", "科 室"),
    ("base", "device_serial", "天平唯一号"),
    ("base", "max", "Max(g)"),
    ("base", "division", "d(mg)"),
    ("base", "method", "内部校正方式："),
    ("base", "verified_on", "校验日期"),
    ("conditions", "cleanliness", "清洁"),
    ("conditions", "level_status", "水平调节"),
    ("conditions", "inner_calib", "内部校正是否通过"),
    ("data", "remark", "备注"),
    ("data", "set_no", "砝码唯一号"),
    ("data", "measurements", "测量数据"),
    ("data", "outer_calib", "外部校正是否通过"),
    ("data", "abnormal_note", "备注"),
    ("conclusion", "operator", "校验人员签名"),
    ("conclusion", "reviewer", "复核确认人签名"),
    ("conclusion", "overall_result", "总体结论"),
    ("conclusion", "release_status", "使用前放行"),
    ("conclusion", "reviewed_at", "复核时间"),
    ("conclusion", "submitted_at", "校验人员确认"),
)
DETAIL_ONLY_KEYS = {"overall_result", "release_status", "reviewed_at",
                    "submitted_at"}
FIELD_BY_KEY = {key: (section, label) for section, key, label in FIELD_DEFS}
FIELD_KEYS = tuple(key for _, key, _ in FIELD_DEFS)


def default_schema() -> dict:
    return {
        "title": "电子天平日常校验记录表",
        "fields": [
            {"section": section, "key": key, "label": label, "visible": True,
             "print": key not in DETAIL_ONLY_KEYS}
            for section, key, label in FIELD_DEFS
        ],
    }


def _normalize_schema(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise ValidationError("模板格式不正确")
    title = str(payload.get("title") or "").strip()
    if not title:
        raise ValidationError("模板标题不能为空")
    if len(title) > 100:
        raise ValidationError("模板标题最多 100 个字符")
    raw_fields = payload.get("fields")
    if not isinstance(raw_fields, list) or not raw_fields:
        raise ValidationError("模板至少要有一个字段")

    fields = []
    seen = set()
    for item in raw_fields:
        if not isinstance(item, dict):
            raise ValidationError("模板字段格式不正确")
        key = str(item.get("key") or "").strip()
        if key not in FIELD_BY_KEY:
            raise ValidationError(f"模板字段不合法：{key}")
        if key in seen:
            raise ValidationError(f"模板字段重复：{key}")
        seen.add(key)
        section, default_label = FIELD_BY_KEY[key]
        label = str(item.get("label") or default_label).strip() or default_label
        if len(label) > 40:
            raise ValidationError(f"字段「{label}」名称最多 40 个字符")
        fields.append({
            "section": section, "key": key, "label": label,
            "visible": bool(item.get("visible", True)),
            "print": bool(item.get("print", key not in DETAIL_ONLY_KEYS)),
        })

    for _, key, label in FIELD_DEFS:
        if key not in seen:
            fields.append({"section": FIELD_BY_KEY[key][0], "key": key,
                           "label": label, "visible": True,
                           "print": key not in DETAIL_ONLY_KEYS})
    return {"title": title, "fields": fields}


def _schema_json(schema: dict) -> str:
    return json.dumps(schema, ensure_ascii=False, separators=(",", ":"))


def _parse_schema(text: str | None) -> dict:
    if not text:
        return default_schema()
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return default_schema()
    if not isinstance(data, dict) or not isinstance(data.get("fields"), list):
        return default_schema()
    return data


def ensure_default(db: SQLiteDatabase) -> dict:
    row = template_model.find_by_code(db, "default")
    if row is not None:
        return row
    template_model.insert(
        db, code="default", name="单日天平校验记录表",
        schema_json=_schema_json(default_schema()), actor_id=None)
    return template_model.find_by_code(db, "default")


def _view(db: SQLiteDatabase, row: dict) -> dict:
    version = template_model.version_of(db, row["id"], int(row["current_version"]))
    schema = _parse_schema(version["schema_json"] if version else None)
    return {
        "id": row["id"],
        "code": row["code"],
        "name": row["name"],
        "status": row["status"],
        "currentVersion": row["current_version"],
        "title": schema.get("title"),
        "fields": schema.get("fields") or [],
        "updatedAt": row.get("updated_at"),
    }


def list_templates(db: SQLiteDatabase) -> list[dict]:
    ensure_default(db)
    return [_view(db, row) for row in template_model.list_all(db)]


def get_template(db: SQLiteDatabase, template_id: str) -> dict:
    row = template_model.find_by_id(db, template_id)
    if row is None:
        raise NotFoundError("记录模板不存在")
    return _view(db, row)


def create_template(db: SQLiteDatabase, *, actor: dict | None, name: str,
                    schema: dict, client_ip: str | None = None) -> dict:
    name = str(name or "").strip()
    if not name:
        raise ValidationError("模板名称不能为空")
    code = "tpl-" + name.lower().replace(" ", "-")[:40]
    if template_model.find_by_code(db, code):
        code = f"{code}-{int(time.time())}"
    clean = _normalize_schema(schema)
    template_id = template_model.insert(
        db, code=code, name=name, schema_json=_schema_json(clean),
        actor_id=(actor or {}).get("id"))
    audit.record(
        db, action="config_change", actor=actor, target_type="record_template",
        target_id=template_id, after={"name": name, "title": clean["title"]},
        detail=f"新增记录模板 {name}", client_ip=client_ip)
    return get_template(db, template_id)


def save_template(db: SQLiteDatabase, *, actor: dict | None, template_id: str,
                  name: str, schema: dict, client_ip: str | None = None) -> dict:
    row = template_model.find_by_id(db, template_id)
    if row is None:
        raise NotFoundError("记录模板不存在")
    name = str(name or "").strip()
    if not name:
        raise ValidationError("模板名称不能为空")
    clean = _normalize_schema(schema)
    template_model.save_new_version(
        db, template_id, name=name, schema_json=_schema_json(clean),
        actor_id=(actor or {}).get("id"))
    audit.record(
        db, action="config_change", actor=actor, target_type="record_template",
        target_id=template_id, after={"name": name, "title": clean["title"]},
        detail=f"保存记录模板 {name}", client_ip=client_ip)
    return get_template(db, template_id)


def set_template_active(db: SQLiteDatabase, *, actor: dict | None,
                        template_id: str, active: bool,
                        client_ip: str | None = None) -> dict:
    row = template_model.find_by_id(db, template_id)
    if row is None:
        raise NotFoundError("记录模板不存在")
    if row["code"] == "default" and not active:
        raise ConflictError("默认模板不能停用")
    template_model.set_status(db, template_id, active=active,
                              actor_id=(actor or {}).get("id"))
    audit.record(
        db, action="config_change", actor=actor, target_type="record_template",
        target_id=template_id, after={"active": active},
        detail=f"{'启用' if active else '停用'}记录模板 {row['name']}",
        client_ip=client_ip)
    return get_template(db, template_id)


def resolve_for_balance(db: SQLiteDatabase, balance_id: str | None) -> dict:
    ensure_default(db)
    if balance_id:
        balance = balance_model.find_by_id(db, balance_id)
        if balance and balance.get("template_id"):
            row = template_model.find_by_id(db, balance["template_id"])
            if row and row["status"] == "active":
                return row
    return template_model.find_by_code(db, "default")


def snapshot_for_balance(db: SQLiteDatabase, balance_id: str | None) -> dict:
    row = resolve_for_balance(db, balance_id)
    version = template_model.version_of(db, row["id"], int(row["current_version"]))
    schema = _parse_schema(version["schema_json"] if version else None)
    return {
        "templateId": row["id"],
        "templateVersion": int(row["current_version"]),
        "schema": schema,
    }


def template_for_record(db: SQLiteDatabase, record: dict) -> dict:
    """记录生成时的模板快照；老记录回退到当前默认模板。"""
    raw = record.get("template_snapshot")
    if raw:
        schema = _parse_schema(raw)
        schema["templateId"] = record.get("template_id")
        schema["templateVersion"] = record.get("template_version")
        return schema
    row = ensure_default(db)
    version = template_model.version_of(db, row["id"], int(row["current_version"]))
    schema = _parse_schema(version["schema_json"] if version else None)
    schema["templateId"] = row["id"]
    schema["templateVersion"] = int(row["current_version"])
    return schema


def visible_keys(schema: dict | None, section: str) -> set[str]:
    if not schema:
        return set()
    return {
        item["key"] for item in schema.get("fields", [])
        if item.get("section") == section and item.get("visible", True)
    }


def field_label(schema: dict | None, key: str) -> str:
    for item in (schema or {}).get("fields", []):
        if item.get("key") == key:
            return item.get("label") or key
    return FIELD_BY_KEY.get(key, ("", key))[1]
