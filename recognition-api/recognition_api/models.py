"""识别结果、进度事件与环境报告的数据结构。

这里只做**读取和便利访问**，不重新定义业务含义：``result.json`` 的每个字段
原样保留在 ``.raw`` 里，属性只是语法糖。业务规则（是否合格、误差限）不在本层。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator


# --------------------------------------------------------------------------- #
# 异常
# --------------------------------------------------------------------------- #
class RecognitionError(RuntimeError):
    """识别失败，或调用参数不合法。"""


class RecognitionTimeout(RecognitionError):
    """识别超过给定超时，子进程树已被终止。"""


# --------------------------------------------------------------------------- #
# 进度
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class ProgressEvent:
    """一行引擎输出解析出的进度事件。

    对应 ``main.py`` 的形如::

        [22:32:24] [3/5 OCR] 0.0% | 视频 0.0/393.6 秒 | 已耗时 1 秒 | 采样 1 帧 ...

    也包含非进度行（例如 ``[1/5] 读取视频信息……``），此时 ``percent`` 为 None。
    """

    raw: str
    elapsed: float
    stage: int | None = None          # 1..5
    label: str = ""                   # "OCR" / "ASR" / ""
    percent: float | None = None      # 该阶段的百分比
    video_seconds: float | None = None
    video_total: float | None = None

    @property
    def video_percent(self) -> float | None:
        """按已处理视频位置估算的整体百分比。

        比 ``self.percent`` 更接近用户感知的总进度——``percent`` 只是当前阶段
        内部的百分比（画面阶段或语音阶段各自的进度）。
        """
        if self.video_seconds is None or not self.video_total:
            return None
        return min(100.0, self.video_seconds / self.video_total * 100.0)

    @property
    def message(self) -> str:
        """``[HH:MM:SS]`` 之后的正文。"""
        return self.raw

    def __str__(self) -> str:  # pragma: no cover - 仅用于日志
        if self.percent is not None:
            return f"[{self.stage}/5 {self.label}] {self.percent:.1f}%"
        return f"[{self.stage}/5] {self.raw}"


# --------------------------------------------------------------------------- #
# 单条称量
# --------------------------------------------------------------------------- #
@dataclass
class Measurement:
    """``result.json`` 里 ``measurements`` 数组的一项。"""

    raw: dict[str, Any]

    # -- 语音侧 ---------------------------------------------------------- #
    @property
    def index(self) -> int | None:
        """语音里说的"第几次称量"，不是数组序号。"""
        return self.raw.get("measurement_index")

    @property
    def standard_value_g(self) -> float | None:
        return self.raw.get("standard_value_g")

    @property
    def standard_unit(self) -> str | None:
        return self.raw.get("standard_unit")

    @property
    def raw_text(self) -> str | None:
        return self.raw.get("raw_text")

    @property
    def event_timestamp(self) -> float | None:
        """语音时刻（视频内秒数）。"""
        return self.raw.get("event_timestamp")

    # -- 视觉侧 ---------------------------------------------------------- #
    @property
    def display_value(self) -> str | None:
        """屏幕上真实显示的字符串，保留末尾零。展示必须用这个。"""
        return self.raw.get("display_value")

    @property
    def display_unit(self) -> str | None:
        return self.raw.get("display_unit")

    @property
    def display_decimal_places(self) -> int | None:
        return self.raw.get("display_decimal_places")

    @property
    def measured_value(self) -> float | None:
        """换算为 g 的数值，用于计算；不要用它还原显示格式。"""
        return self.raw.get("measured_value")

    @property
    def measured_unit(self) -> str | None:
        return self.raw.get("measured_unit")

    @property
    def display_reading_timestamp(self) -> float | None:
        """被记录的那个 OCR 示值样本的实际时刻。"""
        return self.raw.get("display_reading_timestamp")

    # -- 匹配侧 ---------------------------------------------------------- #
    @property
    def status(self) -> str | None:
        return self.raw.get("status")

    @property
    def matched(self) -> bool:
        return self.raw.get("status") == "matched"

    @property
    def reason(self) -> str | None:
        return self.raw.get("reason")

    @property
    def reason_message(self) -> str | None:
        return self.raw.get("reason_message")

    @property
    def match_relation(self) -> str | None:
        return self.raw.get("match_relation")

    @property
    def timestamp(self) -> float | None:
        """匹配到的关联时刻（视频内秒数）。"""
        return self.raw.get("timestamp")

    # -- 派生 ------------------------------------------------------------ #
    def deviation_g(self) -> float | None:
        """实测值 − 语音说出的标准值，单位 g。

        ⚠️ 这是**描述性统计**，不是合格判定。本系统没有误差限规格。
        """
        standard, measured = self.standard_value_g, self.measured_value
        if standard is None or measured is None:
            return None
        return measured - standard

    def deviation_mg(self) -> float | None:
        value = self.deviation_g()
        return None if value is None else value * 1000.0

    # -- 透传 ------------------------------------------------------------ #
    def get(self, key: str, default: Any = None) -> Any:
        return self.raw.get(key, default)

    def __getitem__(self, key: str) -> Any:
        return self.raw[key]

    def __contains__(self, key: str) -> bool:
        return key in self.raw


# --------------------------------------------------------------------------- #
# 整体结果
# --------------------------------------------------------------------------- #
@dataclass
class RecognitionResult:
    """一次识别的完整结果。``raw`` 就是 ``result.json`` 的内容。"""

    raw: dict[str, Any]
    output_dir: Path
    seconds: float = 0.0
    events: list[ProgressEvent] = field(default_factory=list)

    @classmethod
    def load(
        cls,
        output_dir: str | Path,
        *,
        seconds: float = 0.0,
        events: list[ProgressEvent] | None = None,
    ) -> "RecognitionResult":
        import json

        output_dir = Path(output_dir)
        path = output_dir / "result.json"
        if not path.is_file():
            raise RecognitionError(
                f"结果文件不存在：{path}。引擎可能中途失败，或输出目录不对。"
            )
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls(raw=raw, output_dir=output_dir, seconds=seconds,
                   events=list(events or []))

    # -- 顶层字段 -------------------------------------------------------- #
    @property
    def balance_id(self) -> str | None:
        return self.raw.get("balance_id")

    @property
    def operator_id(self) -> str | None:
        return self.raw.get("operator_id")

    @property
    def identity_sources(self) -> dict[str, Any]:
        return self.raw.get("identity_sources", {})

    @property
    def warnings(self) -> list[str]:
        return list(self.raw.get("warnings", []))

    @property
    def metrics(self) -> dict[str, Any]:
        return self.raw.get("metrics", {})

    @property
    def time_origin(self) -> dict[str, Any]:
        return self.raw.get("time_origin", {})

    @property
    def asr_info(self) -> dict[str, Any]:
        return self.raw.get("asr_info", {})

    # -- 称量 ------------------------------------------------------------ #
    @property
    def measurements(self) -> list[Measurement]:
        return [Measurement(m) for m in self.raw.get("measurements", [])]

    @property
    def visual_candidates(self) -> list[dict[str, Any]]:
        """有来源时间及原始屏显示值的稳定片段。"""
        return self.raw.get("visual_candidates", [])

    @property
    def unconfirmed_tail(self) -> dict[str, Any] | None:
        return self.raw.get("unconfirmed_tail")

    @property
    def matched(self) -> list[Measurement]:
        return [m for m in self.measurements if m.matched]

    @property
    def unmatched(self) -> list[Measurement]:
        return [m for m in self.measurements if not m.matched]

    def __iter__(self) -> Iterator[Measurement]:
        return iter(self.measurements)

    def __len__(self) -> int:
        return len(self.raw.get("measurements", []))

    # -- 便利视图 -------------------------------------------------------- #
    @property
    def summary(self) -> dict[str, Any]:
        """给界面顶部用的概要。"""
        return {
            "balance_id": self.balance_id,
            "operator_id": self.operator_id,
            "total": len(self),
            "matched": len(self.matched),
            "unmatched": len(self.unmatched),
            "visual_candidate_count": len(self.visual_candidates),
            "recognition_mode": self.raw.get("recognition_mode"),
            "warnings": self.warnings,
            "time_status": self.time_origin.get("status"),
            "seconds": round(self.seconds, 1),
            "output_dir": str(self.output_dir),
        }

    def table(self) -> list[dict[str, Any]]:
        """给表格控件用的行列表（每行是一条称量）。"""
        rows = []
        for m in self.measurements:
            rows.append({
                "index": m.index,
                "standard": m.standard_value_g,
                "display": m.display_value,
                "display_unit": m.display_unit,
                "decimals": m.display_decimal_places,
                "measured_g": m.measured_value,
                "deviation_mg": m.deviation_mg(),
                "status": m.status,
                "match_relation": m.match_relation,
                "reason": m.reason or m.reason_message,
            })
        return rows

    def groups(self) -> dict[float, list[Measurement]]:
        """按语音说出的标准重量分组（典型场景是 3 组 × 3 次）。"""
        out: dict[float, list[Measurement]] = {}
        for m in self.measurements:
            if m.standard_value_g is not None:
                out.setdefault(m.standard_value_g, []).append(m)
        return out


# --------------------------------------------------------------------------- #
# 环境自检
# --------------------------------------------------------------------------- #
@dataclass
class EnvironmentReport:
    """``Recognizer.check_environment()`` 的结果，供客户端做首启动自检。"""

    ok: bool
    engine_root: Path | None = None
    app_dir: Path | None = None
    main_py: Path | None = None
    python_exe: Path | None = None
    python_version: str | None = None
    ffmpeg: Path | None = None
    ffprobe: Path | None = None
    asr_model: bool = False
    ocr_models: dict[str, bool] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def __str__(self) -> str:  # pragma: no cover - 仅用于展示
        lines = [f"{'✅' if self.ok else '❌'} 环境自检"]
        lines.append(f"   引擎目录   : {self.engine_root}")
        lines.append(f"   解释器     : {self.python_exe}  ({self.python_version})")
        lines.append(f"   ffmpeg     : {self.ffmpeg}")
        lines.append(f"   ffprobe    : {self.ffprobe}")
        lines.append(f"   ASR 模型   : {self.asr_model}")
        for name, present in self.ocr_models.items():
            lines.append(f"   OCR {name:<24}: {present}")
        for note in self.notes:
            lines.append(f"   提示       : {note}")
        for problem in self.problems:
            lines.append(f"   问题       : {problem}")
        return "\n".join(lines)
