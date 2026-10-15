"""单任务识别作业。

一次只允许一个作业在跑。活动进度保留在内存中；服务层持久化任务、草稿与证据。

数据来源
--------
- **进度 / 日志**：引擎 stdout。``recognize(on_progress=...)`` 会把每一行回调过来，
  同一个列表既当进度源也当日志源。
- **OCR 文字流**：引擎逐帧写 ``debug/raw_ocr.jsonl``。这里用**字节偏移**增量读取，
  只消费以换行结尾的完整行——否则会读到被缓冲区截断的半行 JSON。

注意：``raw_ocr.jsonl`` 由引擎按 Python 默认缓冲（约 8 KB）写入，每行约 2.2 KB，
所以文字流大约每 4 帧（3 fps 下约 1.3 秒）才落盘一批。这是引擎的写盘行为，
本模块不改动引擎，因此接受这个延迟。
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from uuid import uuid4

import picker
import store
from db import data_dir
from picker import recognizer
from recognition_api import (
    ProgressEvent,
    RecognitionError,
    RecognitionResult,
    terminate,
)

HERE = Path(__file__).resolve().parent
RUNS_DIR = data_dir() / "runs"

#: 单次轮询最多返回多少条文字流（刷新页面后避免一次性灌爆浏览器）
STREAM_BURST_LIMIT = 500

#: 进度/日志事件上限
EVENT_LIMIT = 5000

#: 低于这个时长的样本不写入校准系数——短片段含一次性预热（约 3 秒），会高估
MIN_CALIBRATION_SECONDS = 60.0

_SEGMENTS_RE = re.compile(r"稳定区间\s*(\d+)")
_FRAMES_RE = re.compile(r"采样\s*(\d+)\s*帧")
_VIDEO_RE = re.compile(r"视频\s*([\d.]+)\s*/\s*([\d.]+)\s*秒")
_ELAPSED_RE = re.compile(r"已耗时\s*(\d+)\s*秒")


def _search_int(pattern: re.Pattern, text: str) -> int | None:
    match = pattern.search(text)
    return int(match.group(1)) if match else None


def _search_float(pattern: re.Pattern, text: str, index: int = 1) -> float | None:
    match = pattern.search(text)
    return float(match.group(index)) if match else None


def _stream_entry(obj: dict) -> dict | None:
    """把 ``raw_ocr.jsonl`` 的一行整理成界面要的字段。"""
    reading = obj.get("reading") or {}
    display = reading.get("display_value")
    if display is None:
        return None                       # 这一帧没读到数字，不必上屏
    try:
        timestamp = float(obj.get("timestamp") or reading.get("timestamp") or 0.0)
    except (TypeError, ValueError):
        timestamp = 0.0
    return {
        "timestamp": round(timestamp, 3),
        "displayValue": display,
        "unit": reading.get("unit"),
        "valueG": reading.get("value_g"),
        "raw": reading.get("raw_ocr"),
        "stable": bool(reading.get("stable")),
        "unitSource": reading.get("unit_source"),
    }


class Job:
    """一次识别作业。线程安全：所有共享状态都在 ``self._lock`` 下读写。"""

    def __init__(self, video: str, output_dir: Path, *, duration: float = 0.0,
                 max_seconds: float | None = None, skip_asr: bool = False,
                 video_info: dict | None = None, owner_id=None, record_id=None,
                 plan=None, prepare=None, complete=None, finished=None):
        self.video = video
        self.output_dir = Path(output_dir)
        self.max_seconds = max_seconds
        self.skip_asr = skip_asr
        self.video_info = video_info or {}
        self.id = uuid4().hex
        self.owner_id, self.record_id = owner_id, record_id
        self.plan = plan
        self._prepare, self._complete, self._finished = prepare, complete, finished
        self._engine_video = video
        self._accepting_stop = True

        self.status = "idle"              # idle | running | done | failed | stopped
        self.error: str | None = None
        self.result: RecognitionResult | None = None
        self.stop_requested = False
        self.calibrated = False
        self.per_call: float | None = None

        self._lock = threading.Lock()
        self._stream_read_lock = threading.Lock()
        self._events: list[dict] = []
        self._event_offset = 0
        self._stream: list[dict] = []
        self._stream_offset = 0
        self._tail_stop = threading.Event()
        self.completed = threading.Event()
        self._process = None
        self._started_at: float | None = None
        self._finished_at: float | None = None

        self._duration = duration or 0.0
        # 截断运行时，ETA 要按**本次实际会处理**的秒数算，不能按全片——否则一个
        # 60 秒的诊断跑会显示"预计剩余约 7 分钟"。
        self._effective_seconds = self._duration
        if max_seconds:
            self._effective_seconds = min(self._duration, float(max_seconds))
        self._eta_total = (picker.eta_seconds(self._effective_seconds)[0]
                           if self._effective_seconds else None)

    # ------------------------------------------------------------------ #
    # 生命周期
    # ------------------------------------------------------------------ #
    def start(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self._started_at = time.time()
        with self._lock:
            self.status = "running"
        threading.Thread(target=self._tail_loop, name="job-tail", daemon=True).start()
        threading.Thread(target=self._run, name="job-run", daemon=True).start()

    def stop(self) -> bool:
        """终止整个识别进程树（含 ASR 子进程）。返回是否真的发出了终止。

        走 ``recognition_api.terminate()``：优先 taskkill/killpg 带走整棵树，
        被受限环境拒绝时回退到 ``Popen.kill()``。
        """
        with self._lock:
            if self.status != "running" or not self._accepting_stop:
                return False
            self.stop_requested = True
            process = self._process
        if process is None:
            return True                     # 子进程还没起来，标志位已置，起来即被处理
        terminate(process)
        return True

    # ------------------------------------------------------------------ #
    # 内部
    # ------------------------------------------------------------------ #
    def _on_process(self, process) -> None:
        with self._lock:
            self._process = process
            cancelled = self.stop_requested
        if cancelled:
            terminate(process)

    def _on_progress(self, event: ProgressEvent) -> None:
        raw = event.raw
        entry = {
            "raw": raw,
            "clock": time.strftime("%H:%M:%S"),
            "elapsed": round(event.elapsed, 1),
            "stage": event.stage,
            "label": event.label,
            "percent": event.percent,
            "videoSeconds": event.video_seconds,
            "videoTotal": event.video_total,
            "videoPercent": event.video_percent,
            "segments": _search_int(_SEGMENTS_RE, raw),
            "frames": _search_int(_FRAMES_RE, raw),
        }
        with self._lock:
            self._events.append(entry)
            if len(self._events) > EVENT_LIMIT:
                removed = len(self._events) - EVENT_LIMIT
                del self._events[:removed]
                self._event_offset += removed
        self.output_dir.mkdir(parents=True, exist_ok=True)
        with (self.output_dir / "job.log").open("a", encoding="utf-8") as log:
            log.write(raw + "\n")

    def _run(self) -> None:
        try:
            if self._prepare:
                self._prepare(self)
            if self.stop_requested:
                raise RecognitionError("已中止")
            extra = {}
            if self.plan is not None:
                plan_path = self.output_dir / "measurement_plan_input.json"
                plan_path.write_text(json.dumps(self.plan, ensure_ascii=False), encoding="utf-8")
                extra["extra_args"] = ["--plan", str(plan_path)]
            result = recognizer().recognize(
                video=self._engine_video,
                output=self.output_dir,
                on_progress=self._on_progress,
                on_process=self._on_process,
                max_seconds=self.max_seconds,
                skip_asr=self.skip_asr,
                **extra,
            )
            with self._lock:
                cancelled = self.stop_requested
                if not cancelled:
                    self._accepting_stop = False
            if cancelled:
                with self._lock:
                    self.status = "stopped"
            else:
                if self._complete:
                    self._complete(self, result)
                try:
                    self._finalize(result)
                except OSError:
                    pass  # 耗时校准失败不影响已保存的识别证据。
                with self._lock:
                    self.result = result
                    self.status = "done"
        except RecognitionError as exc:
            with self._lock:
                self.status = "stopped" if self.stop_requested else "failed"
                self.error = None if self.stop_requested else str(exc)
        except Exception as exc:                      # noqa: BLE001  (兜底，避免线程静默死掉)
            with self._lock:
                self.status = "stopped" if self.stop_requested else "failed"
                self.error = None if self.stop_requested else f"{type(exc).__name__}: {exc}"
        finally:
            self._tail_stop.set()
            self._read_stream()                       # 收尾再读一次，别漏最后一批
            with self._lock:
                self._finished_at = time.time()
            if self._finished:
                try:
                    self._finished(self)
                except Exception as exc:
                    with self._lock:
                        self.status = "failed"
                        self.error = f"任务状态保存失败：{exc}"
            self.completed.set()

    @staticmethod
    def _processed_seconds(result: RecognitionResult) -> float:
        """这次**实际处理**了多少秒视频。

        截断运行时这是截断长度，不是全片长度——用全片长度判断会让一个 20 秒的
        诊断跑（含一次性预热，会高估单次耗时）污染校准系数。
        """
        metrics = result.metrics or {}
        duration = (metrics.get("video_metadata") or {}).get("duration") or 0.0
        if metrics.get("max_seconds"):
            duration = min(duration, float(metrics["max_seconds"]))
        return duration

    def _finalize(self, result: RecognitionResult) -> None:
        """成功后：记录最近一次运行；只有实际处理够长才更新校准。

        三个系数都从**同一次运行的同一份 metrics** 算出来，保证自洽：

        - ``per_call_seconds``：画面耗时 / OCR 调用数
        - ``seconds_per_video_second``：画面耗时 / 实际处理秒数（ETA 首选依据）
        - ``calls_per_video_second``：OCR 调用数 / 实际处理秒数（估调用量用）
        """
        store.set_last_run(str(self.output_dir), video=self.video)

        processed = self._processed_seconds(result)
        if processed < MIN_CALIBRATION_SECONDS:
            return

        metrics = result.metrics or {}
        calls = metrics.get("total_ocr_calls") or 0
        visual = metrics.get("visual_seconds") or 0.0
        if not calls or not visual:
            return

        per_call = visual / calls
        store.set_calibration(
            per_call,
            seconds_per_video_second=visual / processed,
            calls_per_video_second=calls / processed,
            sample_seconds=processed,
            source_run=str(self.output_dir),
        )
        self.per_call = per_call
        self.calibrated = True

    # -- OCR 文字流 ---------------------------------------------------- #
    def _tail_loop(self) -> None:
        while not self._tail_stop.is_set():
            self._read_stream()
            self._tail_stop.wait(0.5)

    def _read_stream(self) -> None:
        with self._stream_read_lock:
            self._read_stream_once()

    def _read_stream_once(self) -> None:
        path = self.output_dir / "debug" / "raw_ocr.jsonl"
        try:
            if not path.is_file():
                return
            with path.open("rb") as handle:
                handle.seek(self._stream_offset)
                chunk = handle.read()
        except OSError:
            return

        if not chunk:
            return
        cut = chunk.rfind(b"\n")
        if cut == -1:
            return                                    # 只有半行，等下次
        self._stream_offset += cut + 1

        fresh = []
        for raw_line in chunk[:cut].split(b"\n"):
            if not raw_line.strip():
                continue
            try:
                obj = json.loads(raw_line.decode("utf-8", "replace"))
            except ValueError:
                continue
            entry = _stream_entry(obj)
            if entry is not None:
                fresh.append(entry)

        if fresh:
            with self._lock:
                self._stream.extend(fresh)

    # ------------------------------------------------------------------ #
    # 轮询
    # ------------------------------------------------------------------ #
    def elapsed_seconds(self) -> float:
        if self._started_at is None:
            return 0.0
        end = self._finished_at if self._finished_at else time.time()
        return round(end - self._started_at, 1)

    def _progress_locked(self) -> dict:
        latest = None
        segments = 0
        frames = 0
        for entry in reversed(self._events):
            if latest is None and entry.get("videoPercent") is not None:
                latest = entry
            if entry.get("segments") is not None:
                segments = entry["segments"]
            if entry.get("frames") is not None:
                frames = entry["frames"]
            if latest is not None and segments:
                break

        elapsed = self.elapsed_seconds()
        percent = latest["videoPercent"] if latest else 0.0
        video_seconds = latest["videoSeconds"] if latest else 0.0
        video_total = (latest["videoTotal"] if latest else None) or self._effective_seconds

        # 引擎最后一条带百分比的进度行最多早于结束 5 秒，所以跑完时进度会停在
        # 八十几而不是 100——完成态直接归一到满格，否则界面看起来像没跑完。
        if self.status == "done":
            percent = 100.0
            video_seconds = video_total
            remaining = 0.0
        elif self._eta_total:
            remaining = max(0.0, self._eta_total - elapsed)
        elif percent and percent > 1:
            remaining = max(0.0, elapsed / (percent / 100.0) - elapsed)
        else:
            remaining = None

        return {
            "status": self.status,
            "percent": round(percent or 0.0, 1),
            "videoSeconds": round(video_seconds or 0.0, 1),
            "videoTotal": round(video_total or 0.0, 1),
            "elapsed": elapsed,
            "remaining": None if remaining is None else round(remaining, 1),
            "segments": segments,
            "frames": frames,
            "stage": next((e["stage"] for e in reversed(self._events) if e.get("stage")), None),
            "stageLabel": next((e["label"] for e in reversed(self._events) if e.get("stage")), ""),
        }

    def poll(self, event_index: int, stream_index: int) -> dict:
        """取回自 ``event_index`` / ``stream_index`` 之后的增量。"""
        with self._lock:
            event_total = self._event_offset + len(self._events)
            stream_total = len(self._stream)

            if event_index < 0:
                event_index = 0
            if stream_index < 0:
                stream_index = 0

            # 首次轮询（index=0）时若已积累太多，只给最后一批，避免灌爆浏览器
            if stream_index == 0 and stream_total > STREAM_BURST_LIMIT:
                stream = self._stream[-STREAM_BURST_LIMIT:]
            else:
                stream = self._stream[stream_index:]

            return {
                "status": self.status,
                "event_total": event_total,
                "stream_total": stream_total,
                "events": self._events[max(0, event_index - self._event_offset):],
                "stream": stream,
                "progress": self._progress_locked(),
                "error": self.error,
                "result_ready": self.status == "done",
                "calibrated": self.calibrated,
                "per_call_seconds": self.per_call,
                "output_dir": str(self.output_dir),
                "video": self.video,
                "video_info": self.video_info,
                "runId": self.id,
                "recordId": self.record_id,
            }

    def to_result(self) -> dict | None:
        """给步骤 4 的 ``/api/result`` 用：把 ``result.json`` 转成界面友好的结构。"""
        if self.result is None:
            return None
        result = self.result

        measurements = []
        for m in result.measurements:
            measurements.append({
                "index": m.index,
                "standard": m.standard_value_g,
                "display": m.display_value,
                "unit": m.display_unit,
                "decimals": m.display_decimal_places,
                "measured": m.measured_value,
                "deviationMg": None if m.deviation_mg() is None
                               else round(m.deviation_mg(), 6),
                "status": m.status,
                "relation": m.match_relation,
                "reason": m.reason or m.reason_message,
                "reasonMessage": m.reason_message,
                "timestamp": m.raw.get("timestamp"),
                "displayTimestamp": m.raw.get("display_reading_timestamp"),
                "measurementDatetime": m.raw.get("measurement_datetime"),
                "confidence": m.raw.get("confidence"),
                "diagnostics": m.raw.get("unmatched_diagnostics"),
            })

        groups = []
        for standard, items in sorted(result.groups().items()):
            deviations = [i.deviation_mg() for i in items if i.deviation_mg() is not None]
            if not deviations:
                continue
            groups.append({
                "standard": standard,
                "count": len(items),
                "spreadMg": round(max(deviations) - min(deviations), 6),
                "meanMg": round(sum(deviations) / len(deviations), 6),
            })

        time_origin = result.time_origin or {}
        return {
            "balanceId": result.balance_id,
            "operatorId": result.operator_id,
            "identitySources": result.identity_sources,
            "timeOrigin": time_origin,
            "video": self.video,
            "videoInfo": self.video_info,
            "matched": len(result.matched),
            "total": len(result),
            "seconds": round(result.seconds, 1),
            "timeStatus": {"resolved": "complete"}.get(time_origin.get("status"), time_origin.get("status")),
            "warnings": result.warnings,
            "measurements": measurements,
            "groups": groups,
            "metrics": result.metrics,
            "outputDir": str(result.output_dir),
        }


# --------------------------------------------------------------------------- #
# 单任务管理器
# --------------------------------------------------------------------------- #

_current: Job | None = None
_manager_lock = threading.Lock()


def current() -> Job | None:
    with _manager_lock:
        return _current


def start(video: str, *, max_seconds: float | None = None,
          skip_asr: bool = False, duration: float = 0.0,
          video_info: dict | None = None, registered=None, **options) -> Job:
    """启动一个作业。已有作业在跑时抛 ``RuntimeError``。"""
    global _current

    with _manager_lock:
        if _current is not None and _current.status == "running":
            raise RuntimeError("已有识别任务在运行，请等它结束或先中止。")

        stem = Path(video).stem[:32] or "video"
        output_dir = RUNS_DIR / f"{time.strftime('%Y%m%d_%H%M%S')}_{stem}_{uuid4().hex}"
        job = Job(video, output_dir, duration=duration, max_seconds=max_seconds,
                  skip_asr=skip_asr, video_info=video_info, **options)
        if registered:
            registered(job)
        job.status = "running"  # 在锁内预约，线程启动前也不可再次占用。
        _current = job

    try:
        job.start()
    except Exception:
        with job._lock:
            job.status = "failed"
        if job._finished:
            job._finished(job)
        job.completed.set()
        raise
    return job


def stop_current() -> bool:
    job = current()
    return bool(job and job.stop())
