"""用法示例 / 命令行入口。

    # 1) 只做环境自检（不跑识别，几秒钟）
    python example.py --check

    # 2) 15 秒视觉诊断（最快的一次端到端验证，约 20 秒）
    python example.py --video "E:\\balancejiasu\\balance-baseline\\video\\13d9ccc8268f3f6c7d1dfd33e9716159.mp4" ^
                      --max-seconds 15 --skip-asr

    # 3) 完整识别（含语音，约 5 分钟起）
    python example.py --video "E:\\balancejiasu\\balance-baseline\\video\\13d9ccc8268f3f6c7d1dfd33e9716159.mp4"

    # 4) 指定别的引擎目录
    python example.py --engine "E:\\2026-project-balance" --video "..."

这个文件同时也是给客户端界面参考的"怎么调"的样板：进度回调、ETA 估算、
结果渲染都在这里。
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from recognition_api import (
    Recognizer,
    RecognitionError,
    RecognitionTimeout,
    estimate_seconds,
    find_engine,
    per_call_seconds,
)

HERE = Path(__file__).resolve().parent


def make_progress_printer():
    """返回一个进度回调，在控制台画单行进度条并估算剩余时间。

    界面里把这里换成更新进度条控件即可，逻辑完全一样：

    - ``event.stage``     1..5，判断现在是哪个阶段
    - ``event.video_percent``  按视频位置算的整体百分比（比 event.percent 准）
    - ``event.elapsed``   已用秒数
    """
    state = {"last": 0.0}

    def on_progress(event):
        if event.stage is None:
            return                                   # 跳过非进度行
        now = time.time()
        if now - state["last"] < 0.4:
            return                                   # 限流，别刷爆控制台
        state["last"] = now

        percent = event.video_percent if event.video_percent is not None else event.percent
        if percent is None:
            print(f"\r[{event.stage}/5] {event.raw[:70]:<70}", end="", flush=True)
            return

        filled = int(percent / 2.5)
        bar = "#" * filled + "." * (40 - filled)
        eta = ""
        if percent > 0.5 and event.elapsed > 2:
            remaining = event.elapsed / (percent / 100.0) - event.elapsed
            eta = f"  预计剩余 {remaining / 60:4.1f} 分钟"
        print(f"\r[{bar}] {percent:5.1f}%  已用 {event.elapsed:5.0f}s{eta}",
              end="", flush=True)

    return on_progress


def print_result(result) -> None:
    """把结果打到控制台。界面照这个结构渲染即可。"""
    summary = result.summary
    print()
    print("=" * 78)
    print(f"身份　　：{summary['balance_id']} / {summary['operator_id']}")
    visual_only = summary["recognition_mode"] == "visual_candidates" or (
        not summary["total"] and bool(result.visual_candidates))
    if visual_only:
        print(f"稳定视觉候选：{summary['visual_candidate_count']} 段")
    else:
        print(f"匹配　　：{summary['matched']}/{summary['total']}"
              f"　（未匹配 {summary['unmatched']}）")
    print(f"时间状态：{summary['time_status']}")
    print(f"耗时　　：{summary['seconds']:.1f} 秒")
    print(f"警告　　：{', '.join(summary['warnings']) or '无'}")
    print("=" * 78)

    if visual_only:
        for candidate in result.visual_candidates:
            print(f"{candidate['display_reading_timestamp']:.2f} 秒　"
                  f"{candidate['display_value']} {candidate['display_unit']}")
        tail = result.unconfirmed_tail
        if tail:
            print(f"片尾未确认　{tail['timestamp']:.2f} 秒　"
                  f"{tail['display_value']} {tail.get('display_unit') or '单位未知'}")
        return

    rows = result.table()
    if not rows:
        print("（没有称量记录）")
        return

    header = f"{'#':>3} {'标准g':>9} {'显示示值':>12} {'单位':>4} {'实测g':>12} {'偏差mg':>9}  {'状态':<9} {'关系':<14}"
    print(header)
    print("-" * len(header))
    for row in rows:
        deviation = row["deviation_mg"]
        print(f"{str(row['index']):>3} {row['standard']:>9} "
              f"{str(row['display']):>12} {str(row['display_unit']):>4} "
              f"{str(row['measured_g']):>12} "
              f"{(f'{deviation:+.4f}' if deviation is not None else '-'):>9}  "
              f"{str(row['status']):<9} {str(row['match_relation'] or ''):<14}")

    # 按标准重量分组，给出描述性统计（⚠️ 不是合格判定）
    groups = result.groups()
    if groups:
        print()
        print("按标准重量分组（⚠️ 仅为描述性统计，本系统不做合格判定）：")
        for standard, items in sorted(groups.items()):
            deviations = [i.deviation_mg() for i in items if i.deviation_mg() is not None]
            if not deviations:
                continue
            spread = max(deviations) - min(deviations)
            mean = sum(deviations) / len(deviations)
            print(f"  {standard:>7} g ：{len(items)} 次　"
                  f"偏差 {', '.join(f'{d:+.4f}' for d in deviations)} mg　"
                  f"极差 {spread:.4f} mg　均值 {mean:+.4f} mg")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--engine", help="识别引擎的项目根目录（默认自动探测）")
    parser.add_argument("--python", dest="python_exe", help="运行引擎的解释器")
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--check", action="store_true", help="只做环境自检")
    parser.add_argument("--video", help="输入 MP4")
    parser.add_argument("--output", help="结果目录（默认写在本封装目录的 outputs/ 下）")
    parser.add_argument("--max-seconds", type=float, help="只处理前 N 秒")
    parser.add_argument("--skip-asr", action="store_true", help="跳过语音")
    parser.add_argument("--config", help="自定义 YAML 配置")
    parser.add_argument("--timeout", type=float, help="超时秒数（超时杀掉整个进程树）")
    parser.add_argument("--ffmpeg-dir", help="含 ffmpeg/ffprobe 的目录")
    args = parser.parse_args(argv)

    # ---- 构造 Recognizer -------------------------------------------------- #
    try:
        recognizer = Recognizer(
            engine_root=args.engine,
            python_exe=args.python_exe,
            device=args.device,
            ffmpeg_dir=args.ffmpeg_dir,
            timeout=args.timeout,
        )
    except RecognitionError as exc:
        print(f"初始化失败：{exc}", file=sys.stderr)
        return 2

    print(recognizer)
    print()

    # ---- 环境自检 -------------------------------------------------------- #
    report = recognizer.check_environment()
    print(report)
    if not report.ok:
        print("\n环境不满足，先修上面的问题。", file=sys.stderr)
        return 2
    if args.check:
        print("\n环境自检通过。")
        return 0

    if not args.video:
        parser.error("需要 --video（或用 --check 只做自检）")

    video = Path(args.video).resolve()
    output = Path(args.output).resolve() if args.output else \
        HERE / "outputs" / f"run_{time.strftime('%Y%m%d_%H%M%S')}"

    print(f"视频：{video}")
    print(f"输出：{output}")
    if args.max_seconds:
        print(f"截断：前 {args.max_seconds} 秒")
    if args.skip_asr:
        print("语音：已跳过（仅画面诊断）")
    print()

    # ---- 跑 -------------------------------------------------------------- #
    try:
        result = recognizer.recognize(
            video=video,
            output=output,
            on_progress=make_progress_printer(),
            max_seconds=args.max_seconds,
            skip_asr=args.skip_asr,
            config=args.config,
        )
    except RecognitionTimeout as exc:
        print(f"\n超时：{exc}", file=sys.stderr)
        return 3
    except RecognitionError as exc:
        print(f"\n识别失败：{exc}", file=sys.stderr)
        return 1

    print_result(result)

    # ---- 这台机器的速度基准（客户端首启动自检时用） ---------------------- #
    per_call = per_call_seconds(result)
    if per_call:
        metrics = result.metrics
        duration = metrics.get("video_metadata", {}).get("duration") or 0
        print()
        print(f"本机速度基准：单次 OCR 平均 {per_call * 1000:.0f} ms"
              f"　（{metrics.get('total_ocr_calls')} 次调用 / "
              f"{metrics.get('visual_seconds', 0):.1f} 秒视觉耗时）")
        if duration:
            print(f"据此估算：{duration:.0f} 秒的视频约需 "
                  f"{estimate_seconds(duration, per_call) / 60:.1f} 分钟")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
