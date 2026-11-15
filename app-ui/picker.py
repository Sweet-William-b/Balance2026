"""选视频 → 探测元信息 → 估算处理耗时。

三件事都只依赖标准库：

1. **原生文件对话框**：在独立子进程里跑 ``tkinter.filedialog``。放子进程是为了
   避开两个坑——tkinter 必须在主线程，而且它的 root 和 ``http.server`` 的线程
   模型混在一起容易出问题。
2. **视频元信息**：调 ffprobe 读时长、分辨率、有无音轨。
3. **耗时估算**：调用次数只由引擎配置决定（≈ 视频秒数 × 4.5），所以
   ``耗时 ≈ 调用次数 × 本机单次OCR耗时 + 固定开销``。后两项里只有"单次 OCR
   耗时"随机器变，未校准时用兜底值并标注。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import store

_CST = timezone(timedelta(hours=8))
_TIME_TAGS = ("creation_time", "com.apple.quicktime.creationdate",
              "recording_time", "date", "datetime")


def _parse_time_value(raw: str) -> datetime | None:
    text = (raw or "").strip()
    if not text:
        return None
    # ffprobe/iPhone 常见两种格式：ISO 8601 和 2026-10-31 08:22:00。
    text = text.replace("Z", "+00:00")
    if re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}", text):
        text = text.replace(" ", "T", 1)
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=_CST)
    return moment.astimezone(_CST)


def _suggest_start_time(data: dict, filename: str) -> tuple[str | None, str | None]:
    """从容器标签和文件名提取拍摄时间；只返回明确解析成功的时间。"""
    tags = []
    fmt = (data.get("format") or {}).get("tags") or {}
    tags.append(fmt)
    for stream in data.get("streams") or []:
        tags.append(stream.get("tags") or {})
    for scope in tags:
        for key in _TIME_TAGS:
            moment = _parse_time_value(scope.get(key, ""))
            if moment is not None:
                return moment.isoformat(timespec="seconds"), "video_metadata"

    match = re.search(
        r"(?<!\d)(20\d{2})[-_.]?([01]\d)[-_.]?([0-3]\d)"
        r"[ _T-]?([0-2]\d)[-_.:]?([0-5]\d)[-_.:]?([0-5]\d)(?!\d)",
        filename or "")
    if match:
        try:
            moment = datetime(*(int(part) for part in match.groups()),
                              tzinfo=_CST)
            return moment.isoformat(timespec="seconds"), "filename"
        except ValueError:
            pass
    return None, None

# 复用已完成的引擎封装，避免重复实现解释器/ffmpeg 的探测逻辑
#: 本文件所在目录（app-ui）
_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE.parent / "recognition-api"))

from recognition_api import (  # noqa: E402  (必须在 sys.path 调整之后导入)
    CALLS_PER_VIDEO_SECOND,
    RecognitionError,
    Recognizer,
    estimate_seconds,
)

#: 包根 / 项目根。开发时是 E:\2026-project-balance，打包后是 Balance2026。
_PACKAGE_ROOT = _HERE.parent


def default_engine_root() -> Path:
    """定位识别引擎的根目录（里面要有 ``balance-baseline/main.py``）。

    按顺序找，取第一个命中的：

      1. 环境变量 ``BALANCE_ENGINE``（启动脚本会设，也方便换一份引擎做对照）
      2. **包内布局** ``<包根>\\engine`` —— 交付包就是这个结构
      3. 开发机上引擎的独立位置 ``E:\\balancejiasu``

    ★ 2026-10-14 改：原来直接写死 ``E:\\balancejiasu``，
      打包发给别人后那台机器上没有这个路径，服务根本起不来。
      现在包内布局优先，开发机靠第 3 条兜底，两边都不用配环境变量。
    """
    override = os.environ.get("BALANCE_ENGINE")
    if override:
        return Path(override)

    packaged = _PACKAGE_ROOT / "engine"
    if (packaged / "balance-baseline" / "main.py").is_file():
        return packaged

    return Path(r"E:\balancejiasu")


#: 识别引擎所在的项目根。
ENGINE_ROOT = default_engine_root()

#: 尚未校准时的兜底系数（秒/次）。取的是本机实测值，仅用于给出数量级。
FALLBACK_PER_CALL = 0.25

#: 模型加载 + ASR + 收尾的固定开销，估算总耗时时加上。
OVERHEAD_SECONDS = 25.0

#: 文件对话框给用户的时间上限
DIALOG_TIMEOUT = 300.0

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


class VideoError(RuntimeError):
    """视频不可用（不存在、没有视频轨、ffprobe 读不了等）。"""


# --------------------------------------------------------------------------- #
# 引擎封装（懒加载，只探测一次）
# --------------------------------------------------------------------------- #

_recognizer: Recognizer | None = None


def recognizer() -> Recognizer:
    global _recognizer
    if _recognizer is None:
        try:
            _recognizer = Recognizer(engine_root=ENGINE_ROOT)
        except RecognitionError as exc:
            raise VideoError(f"识别引擎不可用：{exc}") from exc
    return _recognizer


def _ffprobe_path() -> Path:
    ffmpeg_dir = recognizer().ffmpeg_dir
    if not ffmpeg_dir:
        raise VideoError(
            "找不到 ffprobe。请把它放在引擎或本项目的 tools/ffmpeg/ 目录下。"
        )
    exe = ffmpeg_dir / ("ffprobe.exe" if os.name == "nt" else "ffprobe")
    if not exe.is_file():
        exe = ffmpeg_dir / "ffprobe"
    if not exe.is_file():
        raise VideoError(f"ffprobe 不存在：{exe}")
    return exe


# --------------------------------------------------------------------------- #
# 1. 原生文件对话框
# --------------------------------------------------------------------------- #

_DIALOG_CODE = r"""
import sys
try:
    import tkinter as tk
    from tkinter import filedialog
except Exception as exc:                      # tkinter 缺失（少见，但可能）
    sys.stderr.write("tkinter-unavailable: %s" % exc)
    raise SystemExit(2)

# ★ 必须给一个**确定存在**的初始目录。
#   不给的话，Windows 会用外壳文件夹（%USERPROFILE%\Desktop 之类）兜底，
#   而那些目录在受限环境里可能不存在 —— 实测会弹「位置不可用」。
initial = sys.argv[1] if len(sys.argv) > 1 else ""
options = {}
if initial:
    options["initialdir"] = initial

root = tk.Tk()
root.withdraw()
try:
    root.attributes("-topmost", True)
except Exception:
    pass
root.update()

path = filedialog.askopenfilename(
    parent=root,
    title="选择天平校验视频",
    filetypes=[("MP4 视频", "*.mp4"), ("所有文件", "*.*")],
    **options,
)
root.destroy()
sys.stdout.write(path or "")
"""


def _default_video_dir() -> str | None:
    """给文件对话框挑一个**确定存在**的初始目录。

    ★ 这不只是体验问题。对话框拿不到有效初始位置时，会退回到
      ``%USERPROFILE%\\Desktop`` 这类外壳文件夹；那些目录在受限环境里
      可能不存在，Windows 就弹「位置不可用」。
      实测：把 USERPROFILE 指向一个只有缓存的目录时，
      ``Environment.GetFolderPath('Desktop')`` 直接返回空字符串。

    按「最可能放视频的地方」顺序找，取第一个真实存在的目录。
    """
    profile = os.environ.get("USERPROFILE") or os.environ.get("HOME") or ""
    candidates: list[Path] = []
    if profile:
        base = Path(profile)
        candidates += [base / "Videos", base / "Desktop", base / "Downloads", base]
    candidates.append(Path(__file__).resolve().parent / "runs")
    data_dir = os.environ.get("BALANCE_DATA_DIR")
    if data_dir:
        candidates.append(Path(data_dir))

    for candidate in candidates:
        try:
            if candidate.is_dir():
                return str(candidate)
        except OSError:
            continue
    return None


def choose_video() -> str | None:
    """弹出 Windows 原生文件对话框。

    Returns
    -------
    str | None
        选中的绝对路径；用户取消时返回 ``None``。
    """
    python, _ = recognizer().resolve_python()
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    initial = _default_video_dir()
    command = [str(python), "-X", "utf8", "-c", _DIALOG_CODE]
    if initial:
        command.append(initial)               # 作为 sys.argv[1] 传给对话框
    try:
        done = subprocess.run(
            command,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=env, timeout=DIALOG_TIMEOUT, creationflags=_NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        raise VideoError("文件选择窗口等待超时。") from None

    if done.returncode == 2:
        raise VideoError(f"系统缺少 tkinter，无法弹出文件对话框：{done.stderr.strip()}")
    if done.returncode != 0:
        raise VideoError(f"文件对话框启动失败（退出码 {done.returncode}）："
                         f"{(done.stderr or '').strip()[:200]}")

    chosen = (done.stdout or "").strip()
    return chosen or None


# --------------------------------------------------------------------------- #
# 2. 视频元信息
# --------------------------------------------------------------------------- #

def probe_video(path: str | Path) -> dict:
    """用 ffprobe 读视频元信息。"""
    target = Path(path).expanduser().resolve()
    if not target.is_file():
        raise VideoError(f"文件不存在：{target}")

    try:
        done = subprocess.run(
            [str(_ffprobe_path()), "-v", "error",
             "-show_entries", "format=duration,size:format_tags:stream=index,codec_type,width,height:stream_tags",
             "-of", "json", str(target)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=60, creationflags=_NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        raise VideoError("ffprobe 读取超时，文件可能已损坏。") from None

    if done.returncode != 0:
        raise VideoError(f"ffprobe 无法读取这个文件：{(done.stderr or '').strip()[:200]}")

    try:
        data = json.loads(done.stdout)
    except ValueError as exc:
        raise VideoError(f"ffprobe 输出无法解析：{exc}") from exc

    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video is None:
        raise VideoError("这个文件里没有视频轨道。")

    raw_duration = (data.get("format") or {}).get("duration")
    try:
        duration = float(raw_duration)
    except (TypeError, ValueError):
        raise VideoError("读不到视频时长。") from None

    suggested, source = _suggest_start_time(data, target.name)
    return {
        "path": str(target),
        "name": target.name,
        "duration": duration,
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "has_audio": any(s.get("codec_type") == "audio" for s in streams),
        "size_bytes": int((data.get("format") or {}).get("size") or target.stat().st_size),
        "suggested_start_time": suggested,
        "start_time_source": source,
    }


# --------------------------------------------------------------------------- #
# 3. 耗时估算
# --------------------------------------------------------------------------- #

def eta_seconds(duration: float) -> tuple[float, bool]:
    """估算处理耗时。返回 ``(秒, 是否已用实测校准)``。

    优先用实测的"秒墙钟 / 秒视频"比值——它把调用构成的变化（全图 vs 局部、
    彩色 vs 灰度）一并吸收，比"调用率 × 单次耗时"稳。

    注意 ``CALLS_PER_VIDEO_SECOND``（4.5）是从**另一份引擎**测出来的；组员的优化
    引擎靠复用检测几何把实际调用率降到 3.2~4.0，所以未校准时按 4.5 解析估算会
    偏高十几个百分点，只能当数量级看。
    """
    ratio = store.calibration_ratio()
    if ratio:
        return duration * ratio + OVERHEAD_SECONDS, True

    per_call = store.calibration_per_call()
    calibrated = per_call is not None
    eta = estimate_seconds(duration, per_call or FALLBACK_PER_CALL,
                           overhead_seconds=OVERHEAD_SECONDS)
    return eta, calibrated


def describe(path: str | Path) -> dict:
    """探测视频并附上处理耗时估算。给 ``/api/pick`` 直接用。"""
    info = probe_video(path)

    eta, calibrated = eta_seconds(info["duration"])
    rate = store.calibration_rate() or CALLS_PER_VIDEO_SECOND

    info.update({
        "ok": True,
        "eta_seconds": eta,
        "eta_calibrated": calibrated,
        "per_call_seconds": store.calibration_per_call() or FALLBACK_PER_CALL,
        "seconds_per_video_second": store.calibration_ratio(),
        "calls_per_video_second": rate,
        "ocr_calls_estimate": int(round(info["duration"] * rate)),
    })
    return info


# --------------------------------------------------------------------------- #
# 独立自测：不开浏览器、不起服务，直接验证"选视频 → 探测 → 估算"整条链路
#     python picker.py
# --------------------------------------------------------------------------- #

if __name__ == "__main__":
    print(f"引擎目录 : {ENGINE_ROOT}")
    try:
        print(f"解释器   : {recognizer().resolve_python()[0]}")
        print(f"ffprobe  : {_ffprobe_path()}")
    except VideoError as exc:
        print(f"环境不满足：{exc}")
        raise SystemExit(2) from None

    per_call = store.calibration_per_call()
    print(f"校准系数 : {per_call:.4f} 秒/次" if per_call
          else f"校准系数 : 未校准（先用兜底 {FALLBACK_PER_CALL} 秒/次）")
    print("-" * 62)

    try:
        chosen = choose_video()
    except VideoError as exc:
        print(f"对话框失败：{exc}")
        raise SystemExit(3) from None

    if not chosen:
        print("已取消选择。")
        raise SystemExit(0)

    try:
        info = describe(chosen)
    except VideoError as exc:
        print(f"视频不可用：{exc}")
        raise SystemExit(4) from None

    print(f"名称     : {info['name']}")
    print(f"路径     : {info['path']}")
    print(f"时长     : {info['duration']:.2f} 秒")
    print(f"分辨率   : {info['width']}x{info['height']}")
    print(f"音轨     : {'有' if info['has_audio'] else '无'}")
    print(f"大小     : {info['size_bytes'] / 1048576:.1f} MB")
    print(f"OCR 调用 : 约 {info['ocr_calls_estimate']} 次")
    print(f"预计耗时 : {info['eta_seconds'] / 60:.1f} 分钟"
          f"{'' if info['eta_calibrated'] else '  （未校准，数量级参考）'}")
