"""记录模板接口。"""

from __future__ import annotations

from services import templates as template_service

from .request import Request


def list_templates(request: Request) -> tuple[int, dict]:
    return 200, {"ok": True, "templates": template_service.list_templates(request.db)}


def get_template(request: Request) -> tuple[int, dict]:
    return 200, {"ok": True,
                 "template": template_service.get_template(
                     request.db, request.path_param("id"))}


def create_template(request: Request) -> tuple[int, dict]:
    template = template_service.create_template(
        request.db, actor=request.actor,
        name=request.need_str("name", label="模板名称"),
        schema=request.get("schema") or {},
        client_ip=request.client_ip,
    )
    return 201, {"ok": True, "template": template}


def save_template(request: Request) -> tuple[int, dict]:
    template = template_service.save_template(
        request.db, actor=request.actor,
        template_id=request.path_param("id"),
        name=request.need_str("name", label="模板名称"),
        schema=request.get("schema") or {},
        client_ip=request.client_ip,
    )
    return 200, {"ok": True, "template": template}


def set_status(request: Request) -> tuple[int, dict]:
    active = request.get("active")
    if not isinstance(active, bool):
        from services.errors import ValidationError
        raise ValidationError("字段 active 必须是 true 或 false")
    template = template_service.set_template_active(
        request.db, actor=request.actor,
        template_id=request.path_param("id"), active=active,
        client_ip=request.client_ip)
    return 200, {"ok": True, "template": template}
