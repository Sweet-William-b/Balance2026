"""人员、受控台账与持久化校验草稿接口。"""
from pathlib import Path
from models import accounts as people, records as model
from services import accounts, catalog, records, workflow, record_query, audit_query, pdf_export, audit
from services.errors import ForbiddenError, NotFoundError
from .request import FileResponse, DownloadResponse


def users(r):
    return 200, {"users": accounts.list_people(r.db)}


def save_user(r):
    ident = (r.body.get("_params") or {}).get("id")
    return (200 if ident else 201), {"user": accounts.save_person(r.db, r.actor, r.body, ident)}


def reset_password(r):
    return 200, {"user": accounts.reset_password(r.db, r.actor, r.path_param("id"), r.body, client_ip=r.client_ip)}


def bootstrap_admin(r):
    if not r.is_local:
        raise ForbiddenError("首位管理员只能由已登录人员在服务器本机创建")
    return 201, {"user": accounts.bootstrap_admin(r.db, r.actor, r.body)}


def catalogs(r):
    return 200, catalog.data(r.db, r.actor)


def save_balance(r):
    ident = (r.body.get("_params") or {}).get("id")
    return (200 if ident else 201), {"balance": catalog.save_balance(r.db, r.actor, r.body, ident)}


def save_weights(r):
    ident = (r.body.get("_params") or {}).get("id")
    return (200 if ident else 201), {"weightSet": catalog.save_weight_set(r.db, r.actor, r.body, ident)}


def listing(r):
    return 200, record_query.listing(r)


def record_filters(r):
    return 200, record_query.options(r.db,r.actor,r.q("scope"))


def export_pdf(r):
    path,filename=pdf_export.export(r.db,r.actor,r.path_param("id"),client_ip=r.client_ip)
    return 200, FileResponse(path,"application/pdf",filename)


def audit_listing(r):
    return 200, audit_query.listing(r)


def audit_options(r):
    return 200, audit_query.options(r.db)


def audit_detail(r):
    return 200, audit_query.detail(r.db,r.path_param("id"))


def audit_archive(r):
    data=audit_query.archive(r)
    audit.record(r.db,action="export",actor=r.actor,target_type="audit_log",detail="审计日志离线归档",client_ip=r.client_ip)
    return 200, DownloadResponse(data,"application/json; charset=utf-8","audit-archive.json")


def detail(r):
    return 200, records.get(r.db, r.actor, r.path_param("id"))


def save_record(r):
    ident = (r.body.get("_params") or {}).get("id")
    return (200 if ident else 201), records.save(r.db, r.actor, r.body, ident)


def video(r):
    row = records.owned(r.db, r.actor, r.path_param("id"))
    file = model.file(r.db, row["video_file_id"]) if row["video_file_id"] else None
    if not file or not Path(file["abs_path"]).is_file():
        raise NotFoundError("视频证据不存在或尚未导入")
    return 200, FileResponse(Path(file["abs_path"]), file["mime"] or "video/mp4")


def submit(r):
    return 200, workflow.submit(r.db, r.actor, r.path_param("id"), r.body)


def review(r):
    return 200, workflow.review(r.db, r.actor, r.path_param("id"), r.body)


def request_identity(r):
    return 200, workflow.request_identity(r.db, r.actor, r.path_param("id"), r.body)


def authorize_identity(r):
    return 200, workflow.authorize_identity(r.db, r.actor, r.path_param("id"), r.body)


def request_correction(r):
    return 201, workflow.request_correction(r.db, r.actor, r.path_param("id"), r.body)


def decide_correction(r):
    return 200, workflow.decide_correction(r.db, r.actor, r.path_param("id"), r.body)


def history_detail(r):
    records.owned(r.db, r.actor, r.path_param("id"))
    value = model.history_detail(r.db, r.path_param("id"), r.path_param("versionId"))
    if not value:
        raise NotFoundError("版本痕迹不存在")
    return 200, value
