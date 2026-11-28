"""浏览器保存后的正式 PDF 受控回传、版本绑定及完整性校验。"""
import base64
import hashlib
import json
import threading
import unicodedata
from html.parser import HTMLParser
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


def _normalized(text):
    text = "".join(unicodedata.normalize("NFKC", text).split())
    return text.replace("□√", "☑").replace("□", "☐")


class _PrintRows(HTMLParser):
    """Extract the visible table rows from the same form the browser prints."""

    def __init__(self, html):
        super().__init__()
        self.rows = []
        self.parts = None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.parts = []

    def handle_data(self, data):
        if self.parts is not None:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag == "tr" and self.parts is not None:
            row = _normalized("".join(self.parts))
            if row:
                self.rows.append(row)
            self.parts = None


def _validate_pages(content, expected_rows=()):
    from pypdfium2 import PdfDocument, PdfiumError

    lines = []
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
                    if expected_rows:
                        text = page.get_textpage()
                        try:
                            lines.extend(filter(None, map(_normalized, text.get_text_range().splitlines())))
                        finally:
                            text.close()
                finally:
                    page.close()
    except PdfiumError as exc:
        raise ValidationError("PDF 无法打开或页面损坏，请重新保存后上传") from exc

    # A cell can wrap across lines. Match each printed row exactly and in order.
    index = 0
    for expected in expected_rows:
        while index < len(lines) and not expected.startswith(lines[index]):
            index += 1
        row = ""
        while index < len(lines) and len(row) < len(expected):
            row += lines[index]
            index += 1
        if row != expected:
            raise ValidationError("PDF 内容与当前确认版本不一致，请从本记录重新保存 PDF 后上传")


def _manifest(notes):
    try:
        data = json.loads(notes or "{}")
        return data if isinstance(data, dict) and data.get("pdfExport") == 1 else {}
    except (TypeError, ValueError):
        return {}


def _store_pdf(db, *, actor, records, content, manifest=None, expected_rows=(), client_ip=None):
    from models import verification as vm

    if len(content) > MAX_PDF_BYTES or not content.startswith(b"%PDF-") or b"%%EOF" not in content[-2048:]:
        raise ValidationError("请提供完整的 PDF 文件（最大 20 MB）")
    _validate_pages(content, expected_rows)
    digest = hashlib.sha256(content).hexdigest()
    record = records[0]["record"]
    rid = record["id"]
    multi = manifest and manifest["kind"] == "multi"
    version = None if multi else record["versionNo"]
    notes = json.dumps(manifest, ensure_ascii=False) if manifest else None
    file_id = new_id()
    path = None
    try:
        with db.transaction():
            for data in records:
                item = data["record"]
                current = vm.find(db, item["id"])
                if not current or current["status"] != "confirmed" or current["version_no"] != item["versionNo"]:
                    raise ConflictError("记录状态或版本已变化，请刷新后重新导出")
            existing = db.query_one(
                "SELECT id, version_no, size_bytes, sha256, rel_path FROM file_object "
                "WHERE verification_id = ? AND kind = 'pdf' AND version_no IS ? "
                "AND notes IS ? AND sha256 = ?", (rid, version, notes, digest))
            if existing and existing["rel_path"] and (db.path.parent / existing["rel_path"]).is_file():
                existing.pop("rel_path")
                return existing
            folder = db.path.parent / "files" / "pdf"
            folder.mkdir(parents=True, exist_ok=True)
            destination = folder / f"{file_id}.pdf"
            with destination.open("xb") as target:
                path = destination
                target.write(content)
            for data in records:
                item = data["record"]
                evidence.save_revision(db, item["id"], item["versionNo"], data)
            evidence.attach_pdf(db, file_id, rid, version, path.resolve(), len(content), digest, notes=notes)
            audit.record(db, action="export", actor=actor, target_type="verification", target_id=rid,
                         after={"file_id": file_id, "version": version, "sha256": digest,
                                "records": manifest["records"] if manifest else None},
                         detail="多日校验 PDF 已归档" if multi else "正式 PDF 已归档", client_ip=client_ip)
    except Exception:
        if path:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    return {"id": file_id, "version_no": version, "sha256": digest, "size_bytes": len(content)}


def archive(db, *, actor, record_id, version, data_base64, client_ip=None):
    from .record_print import build_print_payload, render_single_day_html
    from .verification import get_record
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
        payload = build_print_payload(db, actor=actor, record_id=record_id, log_export=False)
        if payload["record"]["versionNo"] != version:
            raise ConflictError("记录状态或版本已变化，请重新导出当前正式版本")
        expected_rows = _PrintRows(render_single_day_html(payload, auto_print=False)).rows
        return _store_pdf(db, actor=actor, records=[data], content=content,
                          expected_rows=expected_rows, client_ip=client_ip)
    except Exception as exc:
        detail = f"PDF 归档失败：{str(exc)[:300]}"
        audit.record(db, action="export", result="failed", actor=actor, target_type="verification",
                     target_id=record_id, after={"version": version}, detail=detail, client_ip=client_ip)
        if isinstance(exc, OSError):
            raise ArchiveWriteError("PDF 无法写入归档目录，请恢复目录写入权限或磁盘空间后重试") from exc
        raise


def archive_export(db, *, actor, records, content, filename, kind, client_ip=None):
    headers = [data["record"] for data in records]
    manifest = {
        "pdfExport": 1, "kind": kind, "filename": filename,
        "balance": headers[0]["balance"]["serialNo"],
        "records": [{"id": item["id"], "recordNo": item["recordNo"], "versionNo": item["versionNo"],
                     "verifiedOn": item["verifiedOn"], "operator": (item.get("operator") or {}).get("name")}
                    for item in headers],
    }
    try:
        return _store_pdf(db, actor=actor, records=records, content=content,
                          manifest=manifest, client_ip=client_ip)
    except OSError as exc:
        raise ArchiveWriteError("PDF 无法写入归档目录，请恢复目录写入权限或磁盘空间后重试") from exc


def history(db, *, limit, offset):
    items = []
    for row in evidence.pdf_history(db, limit=limit, offset=offset):
        meta = _manifest(row["notes"])
        items.append({
            "id": row["id"], "kind": meta.get("kind", "single"), "createdAt": row["created_at"],
            "balance": meta.get("balance", row["balance_serial"]),
            "records": meta.get("records") or [{"recordNo": row["record_no"], "versionNo": row["version_no"],
                                                "verifiedOn": row["verified_on"], "operator": row["operator_name"]}],
        })
    return {"items": items, "total": evidence.pdf_history_count(db)}


def download(db, *, actor, file_id):
    from .verification import get_record
    item = evidence.pdf_file(db, file_id)
    if not item:
        raise NotFoundError("PDF 不存在")
    manifest = _manifest(item["notes"])
    if manifest.get("kind") == "multi":
        if (actor or {}).get("role") != "reviewer":
            raise ForbiddenError("仅复核确认人员可下载多日 PDF")
    else:
        get_record(db, item["verification_id"], actor=actor)
    path = (db.path.parent / item["rel_path"]).resolve()
    root = (db.path.parent / "files" / "pdf").resolve()
    if path.parent != root or not path.is_file():
        raise NotFoundError("PDF 文件缺失，可恢复备份后重试")
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != item["sha256"]:
        raise ConflictError("PDF 校验失败，请核对备份")
    return {"filename": manifest.get("filename") or f"{item['verification_id']}_v{item['version_no']}.pdf",
            "dataBase64": base64.b64encode(content).decode("ascii"), "sha256": item["sha256"]}
