"""multipart/form-data 流式解析。

★ 为什么不用 ``cgi.FieldStorage``：
   协议允许 2 GB 视频，FieldStorage 的行为和限制不够可控；这里按边界流式
   写盘，内存里只保留一个读缓冲。
★ 支持字段与文件任意顺序；文件必须恰好一个。
★ 解析失败/超限会删除临时文件。
"""

from __future__ import annotations

import uuid
from pathlib import Path

from db import data_dir
from services.errors import (
    PayloadTooLargeError,
    RequestFormatError,
    ValidationError,
)

CHUNK = 64 * 1024
MAX_FIELD_BYTES = 8 * 1024


class _Buffer:
    def __init__(self, stream, length: int):
        self.stream = stream
        self.remaining = length
        self.buf = bytearray()

    def _fill(self) -> bool:
        if self.remaining <= 0:
            return False
        chunk = self.stream.read(min(CHUNK, self.remaining))
        if not chunk:
            self.remaining = 0
            return False
        self.remaining -= len(chunk)
        self.buf.extend(chunk)
        return True

    def read_until(self, delimiter: bytes) -> bytes | None:
        while True:
            index = self.buf.find(delimiter)
            if index >= 0:
                out = bytes(self.buf[:index])
                del self.buf[:index + len(delimiter)]
                return out
            if not self._fill():
                if not self.buf:
                    return None
                raise RequestFormatError("multipart 结构不完整")

    def read_exact(self, size: int) -> bytes:
        while len(self.buf) < size:
            if not self._fill():
                raise RequestFormatError("multipart 结构不完整")
        out = bytes(self.buf[:size])
        del self.buf[:size]
        return out

    def stream_until(self, delimiter: bytes, sink) -> None:
        keep = len(delimiter) - 1
        while True:
            index = self.buf.find(delimiter)
            if index >= 0:
                if index:
                    sink(bytes(self.buf[:index]))
                del self.buf[:index + len(delimiter)]
                return
            if len(self.buf) > keep:
                cut = len(self.buf) - keep
                sink(bytes(self.buf[:cut]))
                del self.buf[:cut]
            if not self._fill():
                raise RequestFormatError("multipart 结构不完整")


def _parse_headers(raw: bytes) -> dict[str, str]:
    headers: dict[str, str] = {}
    for line in raw.decode("latin-1").split("\r\n"):
        if not line.strip():
            continue
        if ":" not in line:
            raise RequestFormatError("multipart 头部格式不正确")
        name, value = line.split(":", 1)
        headers[name.strip().lower()] = value.strip()
    return headers


def _disposition(value: str) -> tuple[str | None, str | None]:
    name = filename = None
    for part in value.split(";"):
        part = part.strip()
        if part.lower().startswith("name="):
            name = part.split("=", 1)[1].strip().strip('"')
        elif part.lower().startswith("filename="):
            filename = part.split("=", 1)[1].strip().strip('"')
    return name, filename


def parse_form(handler, *, boundary: str, max_file_size: int) -> dict:
    """解析 multipart，返回 ``{"fields": {...}, "file": {...}}``。"""
    length = int(handler.headers.get("Content-Length") or 0)
    if length <= 0:
        raise RequestFormatError("缺少 Content-Length")
    # 字段开销按 2 MB 预留；文件本身仍逐块校验
    if length > max_file_size + 2 * 1024 * 1024:
        raise PayloadTooLargeError("上传内容超过大小限制")

    buffer = _Buffer(handler.rfile, length)
    delimiter = b"--" + boundary.encode("latin-1")
    body_delimiter = b"\r\n" + delimiter

    temp_dir = data_dir() / "files" / "tmp"
    temp_dir.mkdir(parents=True, exist_ok=True)
    temp_path = temp_dir / f"{uuid.uuid4().hex}.part"

    fields: dict[str, str] = {}
    file_info: dict | None = None
    written = 0
    sink_file = None

    try:
        preamble = buffer.read_until(delimiter)
        if preamble is None:
            raise RequestFormatError("multipart 缺少起始边界")
        marker = buffer.read_exact(2)
        if marker != b"\r\n":
            raise RequestFormatError("multipart 起始边界格式不正确")

        sink_file = temp_path.open("wb")

        while True:
            headers_raw = buffer.read_until(b"\r\n\r\n")
            if headers_raw is None:
                raise RequestFormatError("multipart 缺少分段头部")
            headers = _parse_headers(headers_raw)
            name, filename = _disposition(
                headers.get("content-disposition", ""))
            if not name:
                raise RequestFormatError("multipart 分段缺少 name")

            if filename is not None:
                if name != "file":
                    raise RequestFormatError("只允许一个名为 file 的文件字段")
                if file_info is not None:
                    raise RequestFormatError("只允许上传一个视频文件")
                sink_file.close()
                sink_file = temp_path.open("wb")
                written = 0

                def sink(chunk: bytes, _name=name) -> None:
                    nonlocal written
                    written += len(chunk)
                    if written > max_file_size:
                        raise PayloadTooLargeError("视频超过大小限制")
                    sink_file.write(chunk)

                buffer.stream_until(body_delimiter, sink)
                file_info = {
                    "path": str(temp_path),
                    "filename": filename,
                    "size": written,
                    "name": name,
                }
                sink_file.close()
                sink_file = None
            else:
                collected = bytearray()

                def sink_field(chunk: bytes) -> None:
                    collected.extend(chunk)
                    if len(collected) > MAX_FIELD_BYTES:
                        raise RequestFormatError("表单字段过大")

                buffer.stream_until(body_delimiter, sink_field)
                fields[name] = collected.decode("utf-8", "replace").strip()

            marker = buffer.read_exact(2)
            if marker == b"--":
                break
            if marker != b"\r\n":
                raise RequestFormatError("multipart 分段边界格式不正确")

        if sink_file is not None:
            sink_file.close()
            sink_file = None
        if file_info is None:
            raise ValidationError("缺少视频文件（字段名 file）")
        return {"fields": fields, "file": file_info}
    except Exception:
        if sink_file is not None:
            try:
                sink_file.close()
            except Exception:                   # noqa: BLE001
                pass
        temp_path.unlink(missing_ok=True)
        raise
