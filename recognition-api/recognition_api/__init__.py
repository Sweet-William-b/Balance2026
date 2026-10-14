"""把天平校验识别引擎封装成可复用的本地模块。

设计要点
--------
1. **子进程调用**，不在当前进程 import Paddle/Whisper。原因：ASR 的
   CTranslate2 与 Paddle 的原生库在同一进程会冲突；``main.py`` 是按脚本写的
   （argv + 模块级副作用）；子进程还能隔离崩溃。
2. **不往 C 盘写任何文件**。所有缓存/临时目录都重定向到本模块目录下：
   - Paddle 的 ``DATA_HOME`` 由 ``USERPROFILE`` 决定（注意**不是** ``HOME``，
     Python 的 ``ntpath.expanduser`` 在 Windows 上只看 ``USERPROFILE``）；
   - Python 的临时目录由 ``TMPDIR`` / ``TEMP`` / ``TMP`` 决定；
   - PaddleX / HuggingFace / ModelScope 缓存由各自的 ``*_CACHE*`` 决定，
     引擎的 ``main.py`` 已用 ``os.environ.setdefault`` 指向引擎自己的 ``.cache``。
3. **解释器自动探测并实际试跑**。随包的 ``.venv`` 常常指向别人电脑的基础
   Python（``pyvenv.cfg`` 的 ``home`` 是绝对路径），直接调用会报
   ``No Python at ...``。这里会依次探测候选解释器，用 ``--version`` 实际验证。
"""

from __future__ import annotations

__version__ = "0.1.0"

from .models import (
    EnvironmentReport,
    Measurement,
    ProgressEvent,
    RecognitionError,
    RecognitionResult,
    RecognitionTimeout,
)
from .recognizer import (
    CALLS_PER_VIDEO_SECOND,
    OCR_MODEL_NAMES,
    Recognizer,
    estimate_seconds,
    find_engine,
    parse_progress_line,
    per_call_seconds,
    terminate,
    terminate_tree,
)

__all__ = [
    "Recognizer",
    "find_engine",
    "parse_progress_line",
    "per_call_seconds",
    "estimate_seconds",
    "terminate",
    "terminate_tree",
    "CALLS_PER_VIDEO_SECOND",
    "OCR_MODEL_NAMES",
    "RecognitionResult",
    "Measurement",
    "ProgressEvent",
    "EnvironmentReport",
    "RecognitionError",
    "RecognitionTimeout",
    "__version__",
]
