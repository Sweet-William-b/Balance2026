"""Render and retain the exact PDF returned to the reviewer."""
import base64
import re

from . import audit, pdf_archive, record_pdf_layout, record_print
from .errors import ServiceError, ValidationError


class PdfRenderError(ServiceError):
    http_status = 500
    code = "pdf_render_failed"


def export(db, *, actor, record_ids, kind, client_ip=None):
    if kind not in ("single", "multi"):
        raise ValidationError("请选择单日或多日导出")
    if kind == "single" and (not isinstance(record_ids, list) or len(record_ids) != 1):
        raise ValidationError("单日导出请选择一条校验记录")

    records = record_print.selected_weekly_records(db, actor=actor, record_ids=record_ids)
    first = records[0]["record"]
    if kind == "single":
        payload = record_print.single_day_payload(records[0])
        filename = payload["filename"]
        html = record_print.render_single_day_html(payload, auto_print=False)
    else:
        serial = first["balance"]["serialNo"] or "天平"
        filename = f"{serial}_{first['verifiedOn']}_{records[-1]['record']['verifiedOn']}_多日天平校验记录"
        html = record_print.render_weekly_html({
            "filename": filename, "pages": record_print.weekly_pages(records),
        }, auto_print=False)
    filename = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", filename) + ".pdf"
    try:
        try:
            content = record_pdf_layout.render_pdf(html)
        except ImportError as exc:
            raise PdfRenderError("PDF 生成组件未安装，请检查 ReportLab 依赖") from exc
        archived = pdf_archive.archive_export(db, actor=actor, records=records, content=content,
                                             filename=filename, kind=kind, client_ip=client_ip)
    except Exception as exc:
        audit.record(db, action="export", result="failed", actor=actor, target_type="verification",
                     target_id=first["id"], detail=f"导出 PDF 失败：{str(exc)[:300]}", client_ip=client_ip)
        if isinstance(exc, ServiceError):
            raise
        raise PdfRenderError("生成 PDF 失败，请重试。") from exc
    return {"id": archived["id"], "filename": filename,
            "dataBase64": base64.b64encode(content).decode("ascii")}
