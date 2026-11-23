"""浏览器保存后的正式 PDF 受控回传、版本绑定及完整性校验。"""
import base64
import hashlib
import threading
from pathlib import Path

from db import new_id
from models import evidence
from . import audit
from .errors import ConflictError, ForbiddenError, NotFoundError, ServiceError, ValidationError

MAX_PDF_BYTES = 20 * 1024 * 1024
_pdf_lock = threading.Lock()


class ArchiveWriteError(ServiceError):
    http_status = 500
    code = "pdf_archive_write_failed"


def _validate_pages(content):
    from pypdfium2 import PdfDocument, PdfiumError

    # PDFium 的调用需要串行，归档请求可能由不同 HTTP 线程同时处理。
    try:
        with _pdf_lock, PdfDocument(content) as document:
            if len(document) == 0:
                raise ValidationError("PDF 没有可归档的页面")
            for index in range(len(document)):
                page = document[index]
                try:
                    width, height = page.get_size()
                    if not (width > 0 and height > 0):
                        raise ValidationError("PDF 含有无效页面")
                finally:
                    page.close()
    except PdfiumError as exc:
        raise ValidationError("PDF 无法打开或页面损坏，请重新保存后上传") from exc


def archive(db, *, actor, record_id, version, data_base64, client_ip=None):
    from models import verification as vm
    from .verification import get_record
    path = None
    try:
        if (actor or {}).get("role") != "reviewer":
            raise ForbiddenError("仅复核确认人员可归档正式 PDF")
        data = get_record(db, record_id, actor=actor)
        record = data["record"]
        if record["status"] != "confirmed" or version != record["versionNo"]:
            raise ConflictError("记录状态或版本已变化，请重新导出当前正式版本")
        if not isinstance(data_base64, str) or len(data_base64) > (MAX_PDF_BYTES * 4 // 3 + 8):
            raise ValidationError("PDF 超过 20 MB 大小限制")
        try:
            content = base64.b64decode(data_base64, validate=True)
        except (ValueError, TypeError):
            raise ValidationError("PDF 文件编码不正确")
        if len(content) > MAX_PDF_BYTES or not content.startswith(b"%PDF-") or b"%%EOF" not in content[-2048:]:
            raise ValidationError("请上传完整 PDF 文件（最大 20 MB）")
        _validate_pages(content)
        digest = hashlib.sha256(content).hexdigest()
        with db.transaction():
            current = vm.find(db, record_id)
            if not current or current["status"] != "confirmed" or current["version_no"] != version:
                raise ConflictError("记录状态或版本已变化，请重新导出当前正式版本")
            for item in evidence.pdfs(db, record_id):
                if item["version_no"] == version and item["sha256"] == digest:
                    return item
            file_id = new_id()
            folder = db.path.parent / "files" / "pdf"
            folder.mkdir(parents=True, exist_ok=True)
            destination = folder / f"{file_id}.pdf"
            with destination.open("xb") as target:
                path = destination
                target.write(content)
            evidence.save_revision(db, record_id, version, data)
            evidence.attach_pdf(db, file_id, record_id, version, path.resolve(), len(content), digest)
            audit.record(db, action="export", actor=actor, target_type="verification", target_id=record_id,
                         after={"file_id": file_id, "version": version, "sha256": digest},
                         detail="正式 PDF 已归档", client_ip=client_ip)
        return {"id": file_id, "version_no": version, "sha256": digest, "size_bytes": len(content)}
    except Exception as exc:
        detail = f"PDF 归档失败：{str(exc)[:300]}"
        if path:
            try:
                path.unlink(missing_ok=True)
            except OSError as cleanup_error:
                detail += f"；临时文件清理失败：{str(cleanup_error)[:150]}"
        audit.record(db, action="export", result="failed", actor=actor, target_type="verification",
                     target_id=record_id, after={"version": version}, detail=detail, client_ip=client_ip)
        if isinstance(exc, OSError):
            raise ArchiveWriteError("PDF 无法写入归档目录，请恢复目录写入权限或磁盘空间后重试") from exc
        raise


def download(db, *, actor, file_id):
    from .verification import get_record
    item = evidence.pdf_file(db, file_id)
    if not item:
        raise NotFoundError("PDF 不存在")
    get_record(db, item["verification_id"], actor=actor)
    path = (db.path.parent / item["rel_path"]).resolve()
    root = (db.path.parent / "files" / "pdf").resolve()
    if path.parent != root or not path.is_file():
        raise NotFoundError("PDF 文件缺失，可恢复备份后重试")
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != item["sha256"]:
        raise ConflictError("PDF 校验失败，请核对备份")
    return {"filename": f"{item['verification_id']}_v{item['version_no']}.pdf",
            "dataBase64": base64.b64encode(content).decode("ascii"), "sha256": item["sha256"]}
