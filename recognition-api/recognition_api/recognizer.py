"""识别引擎的本地封装。

对外只有一个类 :class:`Recognizer`：

    from recognition_api import Recognizer

    rec = Recognizer(engine_root=r"E:\\balancejiasu")
    print(rec.check_environment())

    result = rec.recognize(
        video=r"...\\13d9....mp4",
        output=r"...\\outputs\\run_001",
        on_progress=lambda e: print(e.video_percent, e),
    )
    print(result.summary)
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable, Iterable, Sequence

from .models import (
    EnvironmentReport,
    ProgressEvent,
    RecognitionError,
    RecognitionResult,
    RecognitionTimeout,
)

# --------------------------------------------------------------------------- #
# 常量与工具
# --------------------------------------------------------------------------- #

#: 引擎每次 OCR 调用对应的平均耗时估算系数。
#: 由配置决定，与机器无关：``sample_fps(3) + global_fps(1) + 灰度回退(约0.5)``。
#: 实测验证：13d9 = 1777/393.6 = 4.52；295e = 1247/272.4 = 4.58。
CALLS_PER_VIDEO_SECOND = 4.5

OCR_MODEL_NAMES = ("PP-OCRv5_mobile_det", "PP-OCRv5_mobile_rec", "en_PP-OCRv3_mobile_rec")

_PACKAGE_ROOT = Path(__file__).resolve().parent
DEFAULT_WRAPPER_ROOT = _PACKAGE_ROOT.parent

#: 自动探测引擎时的候选根目录。**顺序有意义，取第一个命中的。**
#:
#: ★ 第一项是**包内布局** ``<包根>\engine`` —— 交付包就是这个结构。
#:   2026-10-14 加：原来只列了几个写死的绝对路径，
#:   打包发给别人后那台机器上没有这些路径，引擎就找不到了。
#:   包内布局放最前面，开发机靠后面几条兜底。
DEFAULT_ENGINE_CANDIDATES: tuple[str, ...] = (
    str(DEFAULT_WRAPPER_ROOT / "engine"),
    r"E:\balancejiasu",
    r"E:\2026-project-balance",
    r"D:\NJUST\2026-project-balance",
)

_LINE_RE = re.compile(r"^\[(?P<clock>\d{2}:\d{2}:\d{2})\]\s*(?P<body>.*)$")
_STAGE_RE = re.compile(r"^\[(?P<stage>\d)/5\s*(?P<label>[^\]]*)\]\s*(?P<rest>.*)$")
_PERCENT_RE = re.compile(r"(?P<percent>\d+(?:\.\d+)?)\s*%")
_VIDEO_RE = re.compile(r"视频\s*(?P<at>\d+(?:\.\d+)?)\s*/\s*(?P<total>\d+(?:\.\d+)?)\s*秒")


def find_engine(candidates: Sequence[str | Path] | None = None) -> Path:
    """在候选目录里找到包含 ``balance-baseline/main.py`` 的引擎根目录。"""
    for candidate in (candidates or DEFAULT_ENGINE_CANDIDATES):
        path = Path(candidate)
        if (path / "balance-baseline" / "main.py").is_file():
            return path.resolve()
    tried = "\n  ".join(str(c) for c in (candidates or DEFAULT_ENGINE_CANDIDATES))
    raise RecognitionError(
        f"没找到识别引擎（需要 balance-baseline/main.py）。已尝试：\n  {tried}\n"
        f"请用 Recognizer(engine_root=...) 显式指定。"
    )


def parse_progress_line(line: str, elapsed: float) -> ProgressEvent:
    """把引擎的一行输出解析成 :class:`ProgressEvent`。解析不出也不报错。"""
    text = line.rstrip("\r\n")
    stage: int | None = None
    label = ""
    percent: float | None = None
    at: float | None = None
    total: float | None = None

    body = text
    match = _LINE_RE.match(text)
    if match:
        body = match["body"]

    match = _STAGE_RE.match(body)
    if match:
        stage = int(match["stage"])
        label = match["label"].strip()
        body = match["rest"]

    match = _PERCENT_RE.search(body)
    if match:
        percent = float(match["percent"])

    match = _VIDEO_RE.search(body)
    if match:
        at = float(match["at"])
        total = float(match["total"])

    return ProgressEvent(raw=text, elapsed=elapsed, stage=stage, label=label,
                         percent=percent, video_seconds=at, video_total=total)


def per_call_seconds(result: RecognitionResult) -> float | None:
    """从一次运行的结果里算出"这台机器单次 OCR 平均耗时"。

    客户端首启动自检时用它做基准，之后用 :func:`estimate_seconds` 预测耗时。
    """
    metrics = result.metrics
    calls = metrics.get("total_ocr_calls") or 0
    visual = metrics.get("visual_seconds") or 0.0
    if not calls:
        return None
    return visual / float(calls)


def estimate_seconds(
    video_seconds: float,
    per_call: float,
    *,
    calls_per_second: float = CALLS_PER_VIDEO_SECOND,
    overhead_seconds: float = 25.0,
) -> float:
    """估算处理耗时（秒）。

    ``per_call`` 由 :func:`per_call_seconds` 在目标机器上实测得到；
    ``overhead_seconds`` 覆盖模型加载、ASR 与收尾的固定开销。
    """
    return video_seconds * calls_per_second * per_call + overhead_seconds


def _probe_python(exe: Path) -> str | None:
    """实际运行一次 ``--version``。返回版本字符串，失败返回 None。

    随包的 ``.venv`` 常常指向别人电脑的基础 Python，直接调用会返回
    ``No Python at 'C:\\Users\\xxx\\...'`` 并且退出码非 0——所以必须实跑。
    """
    if not exe.is_file():
        return None
    try:
        done = subprocess.run([str(exe), "--version"], capture_output=True,
                              text=True, encoding="utf-8", errors="replace",
                              timeout=30)
    except Exception:
        return None
    if done.returncode != 0:
        return None
    return (done.stdout or done.stderr or "").strip() or None


def terminate_tree(pid: int) -> bool:
    """按 pid 终止整个进程树，返回是否**成功**。

    Windows 用 ``taskkill /F /T``（能连孙进程一起杀），POSIX 用 ``killpg``。
    受限环境（例如带沙箱的会话）里 taskkill 可能被拒绝并打印
    ``ERROR: Access denied``，此时返回 ``False``，调用方应改用 :func:`terminate`
    走 ``Popen.kill()`` 退路。
    """
    if os.name == "nt":
        done = subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                              capture_output=True, text=True)
        return done.returncode == 0

    import signal

    try:
        os.killpg(os.getpgid(pid), signal.SIGKILL)
        return True
    except Exception:
        return False


def terminate(process: subprocess.Popen, timeout: float = 10.0) -> bool:
    """尽力终止进程及其子进程，返回进程是否已退出。

    ``recognize(on_process=...)`` 给出的句柄可以直接传进来，用来实现"中止"。

    先试 :func:`terminate_tree`（能把 ASR 孙进程一起带走）；**被拒绝或超时**时
    退回 ``Popen.kill()``。退路一定会杀掉直接子进程，但孙进程可能残留。
    """
    if process.poll() is not None:
        return True

    if terminate_tree(process.pid):
        try:
            process.wait(timeout=timeout)
            return True
        except subprocess.TimeoutExpired:
            pass

    try:
        process.kill()
        process.wait(timeout=timeout)
        return True
    except Exception:
        return False


# 兼容旧名
_terminate_tree = terminate_tree


# --------------------------------------------------------------------------- #
# 核心类
# --------------------------------------------------------------------------- #
class Recognizer:
    """把识别引擎封装成一个可复用的本地对象。

    Parameters
    ----------
    engine_root:
        识别引擎的项目根目录（里面有 ``balance-baseline/main.py``）。
        传 ``None`` 时用 :func:`find_engine` 自动探测。
    python_exe:
        运行引擎的解释器。默认自动探测并**实际试跑**，因为随包的 ``.venv``
        经常因为 ``pyvenv.cfg`` 指向别人电脑的基础 Python 而不可用。
    device:
        ``"cpu"`` 或 ``"cuda"``。
    ffmpeg_dir:
        含 ``ffmpeg.exe`` / ``ffprobe.exe`` 的目录。默认自动探测。
    scratch_root:
        临时文件与"用户主目录"的落点。**默认放在本封装目录下的 ``.cache``，
        用于保证不往 C 盘写文件。**
    model_cache_root:
        模型缓存目录。默认 ``None``，即沿用引擎自己的 ``.cache``（模型通常
        就在那里，指到别处会触发重新下载）。
    timeout:
        默认超时秒数，``recognize()`` 可覆盖。
    """

    def __init__(
        self,
        engine_root: str | Path | None = None,
        *,
        python_exe: str | Path | None = None,
        device: str = "cpu",
        ffmpeg_dir: str | Path | None = None,
        scratch_root: str | Path | None = None,
        model_cache_root: str | Path | None = None,
        timeout: float | None = None,
    ) -> None:
        self.engine_root = Path(engine_root).resolve() if engine_root else find_engine()
        self.app_dir = self.engine_root / "balance-baseline"
        self.main_py = self.app_dir / "main.py"
        if not self.main_py.is_file():
            raise RecognitionError(f"引擎里找不到入口脚本：{self.main_py}")

        if device not in ("cpu", "cuda"):
            raise ValueError("device 只能是 'cpu' 或 'cuda'")
        self.device = device
        self.timeout = timeout

        self.wrapper_root = DEFAULT_WRAPPER_ROOT
        self.scratch_root = Path(scratch_root).resolve() if scratch_root else \
            self.wrapper_root / ".cache"
        self.model_cache_root = Path(model_cache_root).resolve() if model_cache_root else None

        self._python_exe = Path(python_exe).resolve() if python_exe else None
        self._python_version: str | None = None
        self.ffmpeg_dir = self._resolve_ffmpeg_dir(ffmpeg_dir)

    # ------------------------------------------------------------------ #
    # 探测
    # ------------------------------------------------------------------ #
    def _python_candidates(self) -> Iterable[Path]:
        if self._python_exe:
            yield self._python_exe
        yield self.engine_root / ".venv" / "Scripts" / "python.exe"
        # ★ 交付包：自带的便携 Python（不是 venv，是完整运行时）
        yield self.wrapper_root / "python" / "python.exe"
        yield self.wrapper_root / ".venv" / "Scripts" / "python.exe"
        yield self.wrapper_root.parent / ".venv" / "Scripts" / "python.exe"
        # 兜底：用当前正在跑的解释器（服务由哪个 Python 启动就用哪个）
        yield Path(sys.executable)

    def resolve_python(self) -> tuple[Path, str]:
        """返回第一个能实际启动的解释器及其版本。结果会被缓存。"""
        if self._python_exe and self._python_version:
            return self._python_exe, self._python_version

        rejected: list[str] = []
        for candidate in self._python_candidates():
            version = _probe_python(candidate)
            if version:
                self._python_exe, self._python_version = candidate, version
                return candidate, version
            rejected.append(str(candidate))

        raise RecognitionError(
            "找不到可用的 Python 解释器。已尝试（全部无法启动）：\n  "
            + "\n  ".join(rejected)
            + "\n提示：交付包应当自带 python\\python.exe（便携运行时）。"
              "如果是从开发机直接拷的 .venv，它的 pyvenv.cfg 里 home 指向的是"
              "开发机上的基础 Python，换台机器就用不了 —— "
              "用 Recognizer(python_exe=...) 指定一个可用的 3.10 解释器。"
        )

    def _resolve_ffmpeg_dir(self, given: str | Path | None) -> Path | None:
        if given:
            path = Path(given).resolve()
            return path if (path / "ffprobe.exe").is_file() or (path / "ffprobe").is_file() else None

        candidates = [
            self.engine_root / "tools" / "ffmpeg",
            self.wrapper_root / "tools" / "ffmpeg",
            self.wrapper_root.parent / "tools" / "ffmpeg",
        ]
        for path in candidates:
            if (path / "ffprobe.exe").is_file() or (path / "ffprobe").is_file():
                return path

        # 退回系统 PATH
        from shutil import which

        found = which("ffprobe")
        return Path(found).resolve().parent if found else None

    # ------------------------------------------------------------------ #
    # 环境
    # ------------------------------------------------------------------ #
    def _build_env(self) -> dict[str, str]:
        """构造子进程环境。

        关键：**把所有会写盘的缓存/临时目录都指向 scratch_root**，从而不往 C 盘
        写任何文件。详见模块 docstring。
        """
        env = os.environ.copy()
        cache = self.scratch_root
        for sub in ("home", "tmp", "pycache"):
            (cache / sub).mkdir(parents=True, exist_ok=True)

        if self.ffmpeg_dir:
            env["PATH"] = f"{self.ffmpeg_dir}{os.pathsep}" + env.get("PATH", "")

        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONPYCACHEPREFIX"] = str(cache / "pycache")

        # Paddle 的 dataset DATA_HOME 由 expanduser('~') 决定；Windows 上
        # ntpath.expanduser 只认 USERPROFILE（不看 HOME），所以两个都设。
        env["USERPROFILE"] = str(cache / "home")
        env["HOME"] = str(cache / "home")

        # Python 的 tempfile 依次看 TMPDIR / TEMP / TMP，三个都设保险。
        for key in ("TMPDIR", "TEMP", "TMP"):
            env[key] = str(cache / "tmp")

        if self.model_cache_root:
            root = self.model_cache_root
            env["PADDLE_PDX_CACHE_HOME"] = str(root / "paddlex")
            env["HF_HOME"] = str(root / "huggingface")
            env["MODELSCOPE_CACHE"] = str(root / "modelscope")
        # 引擎的 main.py 会用 setdefault 把其余缓存指向它自己的 .cache；
        # 外部已设的值优先，所以上面只在显式给了 model_cache_root 时才覆盖。

        env.setdefault("PADDLE_PDX_MODEL_SOURCE", "bos")
        return env

    def check_environment(self) -> EnvironmentReport:
        """首启动自检。返回结构化报告，不抛异常（除非引擎目录本身不存在）。"""
        report = EnvironmentReport(
            ok=False,
            engine_root=self.engine_root,
            app_dir=self.app_dir,
            main_py=self.main_py,
            ocr_models={},
        )
        problems = report.problems
        notes = report.notes

        if not self.main_py.is_file():
            problems.append(f"引擎入口不存在：{self.main_py}")
            return report

        # 解释器
        rejected = []
        for candidate in self._python_candidates():
            version = _probe_python(candidate)
            if version:
                report.python_exe, report.python_version = candidate, version
                break
            rejected.append(str(candidate))
        else:
            problems.append("找不到可用的 Python 解释器（候选全部无法启动）")
            notes.extend(f"无法启动：{p}" for p in rejected)

        if report.python_exe and "3.10" not in (report.python_version or ""):
            notes.append(f"引擎要求 Python 3.10，当前是 {report.python_version}")

        # ffmpeg / ffprobe
        if self.ffmpeg_dir:
            for name in ("ffmpeg", "ffprobe"):
                exe = self.ffmpeg_dir / (name + ".exe")
                if not exe.is_file():
                    exe = self.ffmpeg_dir / name
                setattr(report, name, exe if exe.is_file() else None)
        if not report.ffmpeg or not report.ffprobe:
            problems.append(
                "找不到 ffmpeg / ffprobe。请把它们放到引擎或本封装的 "
                "tools/ffmpeg/ 下，或用 Recognizer(ffmpeg_dir=...) 指定。"
            )

        # 模型
        report.asr_model = (self.app_dir / "models" / "faster-whisper-small" / "model.bin").is_file()
        if not report.asr_model:
            problems.append("缺少 ASR 模型 models/faster-whisper-small/model.bin")

        official = self.engine_root / ".cache" / "paddlex" / "official_models"
        for name in OCR_MODEL_NAMES:
            present = (official / name).is_dir() and any((official / name).iterdir())
            report.ocr_models[name] = present
            if not present:
                problems.append(f"缺少 OCR 模型：{official / name}")

        # 盘符提示
        if str(self.engine_root).upper().startswith("C:"):
            notes.append(
                f"引擎位于 C 盘（{self.engine_root}），引擎自己的 .cache 也会落在 C 盘。"
                "如需完全避免，请把引擎放到非系统盘，或用 model_cache_root 指定别处。"
            )
        notes.append(f"临时目录/主目录已重定向到：{self.scratch_root}")

        report.ok = not problems
        return report

    # ------------------------------------------------------------------ #
    # 识别
    # ------------------------------------------------------------------ #
    def build_command(
        self,
        video: str | Path,
        output: str | Path,
        *,
        max_seconds: float | None = None,
        skip_asr: bool = False,
        config: str | Path | None = None,
        extra_args: Sequence[str] = (),
    ) -> list[str]:
        python, _ = self.resolve_python()
        command = [
            str(python), "-X", "utf8", "-u", str(self.main_py),
            "--video", str(Path(video).resolve()),
            "--output", str(Path(output).resolve()),
            "--device", self.device,
        ]
        if config:
            command += ["--config", str(Path(config).resolve())]
        if max_seconds is not None:
            command += ["--max-seconds", str(max_seconds)]
        if skip_asr:
            command += ["--skip-asr"]
        command += list(extra_args)
        return command

    def recognize(
        self,
        video: str | Path,
        output: str | Path,
        *,
        on_progress: Callable[[ProgressEvent], None] | None = None,
        max_seconds: float | None = None,
        skip_asr: bool = False,
        config: str | Path | None = None,
        timeout: float | None = None,
        extra_args: Sequence[str] = (),
        keep_events: int = 500,
        on_process: Callable[[subprocess.Popen], None] | None = None,
    ) -> RecognitionResult:
        """跑一次完整识别。

        Parameters
        ----------
        on_progress:
            每条引擎输出都会回调一次。界面用 ``event.stage is not None``
            过滤出进度行，用 ``event.video_percent`` 画进度条。
            回调里抛异常会被吞掉，不影响识别。
        timeout:
            秒。超时会**终止整个进程树**（含 ASR 子进程）并抛
            :class:`RecognitionTimeout`。
        on_process:
            子进程一启动就回调一次，参数是 ``subprocess.Popen`` 句柄。
            上层可以用它实现「中止」：``terminate_tree(process.pid)``。
            回调里抛异常会被吞掉。

        Returns
        -------
        RecognitionResult
            成功时返回。``result.json`` 不存在或进程退出码非 0 时抛
            :class:`RecognitionError`。
        """
        video_path = Path(video).resolve()
        if not video_path.is_file():
            raise RecognitionError(f"视频不存在：{video_path}")

        output_dir = Path(output).resolve()
        output_dir.mkdir(parents=True, exist_ok=True)

        command = self.build_command(video_path, output_dir, max_seconds=max_seconds,
                                     skip_asr=skip_asr, config=config,
                                     extra_args=extra_args)
        env = self._build_env()

        popen_kwargs: dict = {}
        if os.name == "nt":
            popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            popen_kwargs["start_new_session"] = True

        started = time.perf_counter()
        events: deque[ProgressEvent] = deque(maxlen=max(1, keep_events))

        process = subprocess.Popen(
            command,
            cwd=str(self.app_dir),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            **popen_kwargs,
        )

        if on_process is not None:
            try:
                on_process(process)
            except Exception:
                pass          # 上层回调出错不能影响识别

        def _reader() -> None:
            assert process.stdout is not None
            for line in process.stdout:
                event = parse_progress_line(line, time.perf_counter() - started)
                events.append(event)
                if on_progress is not None:
                    try:
                        on_progress(event)
                    except Exception:
                        pass          # 界面回调出错不能影响识别

        reader = threading.Thread(target=_reader, name="recognizer-stdout", daemon=True)
        reader.start()

        effective_timeout = timeout if timeout is not None else self.timeout
        try:
            returncode = process.wait(timeout=effective_timeout)
        except subprocess.TimeoutExpired:
            terminate(process)
            process.wait()
            reader.join(timeout=5)
            raise RecognitionTimeout(
                f"识别超过 {effective_timeout} 秒，已终止进程树。"
                f"输出目录：{output_dir}"
            ) from None
        finally:
            reader.join(timeout=5)

        elapsed = time.perf_counter() - started

        if returncode != 0:
            tail = "\n".join(e.raw for e in list(events)[-15:])
            raise RecognitionError(
                f"识别子进程退出码 {returncode}。\n最后几行输出：\n{tail}\n"
                f"输出目录：{output_dir}"
            )

        result = RecognitionResult.load(output_dir, seconds=elapsed,
                                        events=list(events))
        return result

    # ------------------------------------------------------------------ #
    def __repr__(self) -> str:  # pragma: no cover - 仅用于调试
        return (f"Recognizer(engine_root={str(self.engine_root)!r}, "
                f"device={self.device!r}, scratch_root={str(self.scratch_root)!r})")
