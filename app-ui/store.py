"""界面自己的小状态文件。

保存两类东西：

- ``calibration``：这台机器"单次 OCR 平均耗时"，用于预测任意视频的处理时间。
  首次运行识别后由实测数据写入；写之前 ``/api/pick`` 只能用兜底值并标注"未校准"。
- ``last_run``：最近一次识别的输出目录，供结果页读取。

放在 ``.cache/state.json``，只用标准库，写入采用「临时文件 + 替换」避免留下半截文件。
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE_DIR = HERE / ".cache"
STATE_PATH = CACHE_DIR / "state.json"

_DEFAULTS = {
    "calibration": None,
    "last_run": None,
}


def _empty() -> dict:
    return json.loads(json.dumps(_DEFAULTS))


def load() -> dict:
    """读取状态。文件不存在或损坏时返回默认值，不抛异常。"""
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _empty()
    if not isinstance(data, dict):
        return _empty()
    merged = _empty()
    merged.update(data)
    return merged


def save(state: dict) -> None:
    """原子写入。"""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    temp = STATE_PATH.with_suffix(".tmp")
    temp.write_text(json.dumps(state, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    os.replace(temp, STATE_PATH)


# --------------------------------------------------------------------------- #
# 校准系数
# --------------------------------------------------------------------------- #

def calibration() -> dict:
    """返回校准记录；没有则返回空 dict。"""
    entry = load().get("calibration")
    return entry if isinstance(entry, dict) else {}


def _positive(entry: dict, key: str) -> float | None:
    value = entry.get(key)
    return float(value) if isinstance(value, (int, float)) and value > 0 else None


def calibration_per_call() -> float | None:
    """本机"单次 OCR 耗时（秒）"。"""
    return _positive(calibration(), "per_call_seconds")


def calibration_ratio() -> float | None:
    """本机"每处理 1 秒视频，画面阶段要花多少秒"。

    这比 :func:`calibration_per_call` **更可靠**：单次 OCR 耗时随调用构成变化很大
    （全图/局部、彩色/灰度 的成本差好几倍），而"秒墙钟/秒视频"是直接量出来的，
    把构成变化一并吸收。
    """
    return _positive(calibration(), "seconds_per_video_second")


def calibration_rate() -> float | None:
    """本机"每处理 1 秒视频要调用多少次 OCR"。用于给出调用次数数量级。"""
    return _positive(calibration(), "calls_per_video_second")


def set_calibration(per_call_seconds: float, *,
                    seconds_per_video_second: float | None = None,
                    calls_per_video_second: float | None = None,
                    sample_seconds: float | None = None,
                    source_run: str | None = None) -> None:
    """记录本机校准。所有系数都应取自一次 **≥60 秒**的实测运行。

    短片段会明显偏高：``visual_seconds`` 含约 3 秒一次性预热，而且开头十秒还没锁定
    ROI，调用构成与稳态差别很大（实测 25 秒样本的调用率是 3.20，60 秒样本是 4.03）。
    调用方必须先确认样本足够长再写。
    """
    if per_call_seconds <= 0:
        raise ValueError("per_call_seconds 必须为正数")
    for name, value in (("seconds_per_video_second", seconds_per_video_second),
                        ("calls_per_video_second", calls_per_video_second)):
        if value is not None and value <= 0:
            raise ValueError(f"{name} 必须为正数")

    def _round(value):
        return None if value is None else round(float(value), 6)

    state = load()
    state["calibration"] = {
        "per_call_seconds": round(float(per_call_seconds), 6),
        "seconds_per_video_second": _round(seconds_per_video_second),
        "calls_per_video_second": _round(calls_per_video_second),
        "sample_seconds": _round(sample_seconds),
        "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "source_run": source_run,
    }
    save(state)


# --------------------------------------------------------------------------- #
# 最近一次运行
# --------------------------------------------------------------------------- #

def last_run() -> str | None:
    entry = load().get("last_run")
    if isinstance(entry, dict):
        return entry.get("output_dir")
    return None


def set_last_run(output_dir: str, *, video: str | None = None) -> None:
    state = load()
    state["last_run"] = {
        "output_dir": str(output_dir),
        "video": video,
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    save(state)
