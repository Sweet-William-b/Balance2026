"""上传策略常量。

★ 第一版按协议确认的口径：
    - 扩展名：mp4 / mov / m4v
    - 单文件上限：2 GB
    - 最大时长：不限制（返回 null）
  后端仍会用 ffprobe 校验真实内容，不只看扩展名。
"""

from __future__ import annotations

from services.tasks import (
    ALLOWED_EXTENSIONS,
    MAX_DURATION_SECONDS,
    MAX_FILE_SIZE_BYTES,
)


def upload_policy() -> dict:
    return {
        "allowed_extensions": list(ALLOWED_EXTENSIONS),
        "max_file_size_bytes": MAX_FILE_SIZE_BYTES,
        "max_duration_seconds": MAX_DURATION_SECONDS,
    }
