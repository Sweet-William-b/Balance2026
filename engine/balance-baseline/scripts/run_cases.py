"""Sequential complete-video runs with logs and a compact machine-readable summary."""
import argparse
import json
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]


def run_logged(command, log, label, heartbeat_seconds=15):
    """Stream worker output to both the console and its UTF-8 log."""
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    started = time.perf_counter()
    with log.open("w", encoding="utf-8") as handle:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   text=True, encoding="utf-8", errors="replace", bufsize=1, env=env)
        lines = Queue()

        def read_output():
            try:
                for line in process.stdout:
                    lines.put(line)
            finally:
                lines.put(None)

        reader = threading.Thread(target=read_output, daemon=True)
        reader.start()
        try:
            while True:
                try:
                    line = lines.get(timeout=heartbeat_seconds)
                except Empty:
                    line = (f"[{label}] 仍在运行，当前视频已耗时 "
                            f"{time.perf_counter() - started:.0f} 秒；等待识别进程的新输出。\n")
                if line is None:
                    break
                handle.write(line)
                handle.flush()
                print(line, end="", flush=True)
            returncode = process.wait()
        except BaseException:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            raise
        finally:
            reader.join(timeout=1)
            process.stdout.close()
    if returncode:
        raise subprocess.CalledProcessError(returncode, command)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--videos", type=Path, default=ROOT.parent / "test_case")
    parser.add_argument("--output", type=Path, default=ROOT / "outputs/evaluation")
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    args = parser.parse_args()
    if not args.videos.is_dir():
        parser.error(f"Video directory does not exist: {args.videos}")
    videos = sorted(p for p in args.videos.iterdir() if p.is_file() and p.suffix.lower() == ".mp4")
    if not videos:
        parser.error("No MP4 files found")
    args.output.mkdir(parents=True, exist_ok=True)
    batch_started = time.perf_counter()
    print(f"发现 {len(videos)} 个 MP4，将依次进行完整识别（OCR + ASR），设备：{args.device}。", flush=True)
    print(f"输入目录：{args.videos.resolve()}\n输出目录：{args.output.resolve()}", flush=True)
    summary = []
    for index, video in enumerate(videos, 1):
        video_started = time.perf_counter()
        label = f"{index}/{len(videos)} {video.name}"
        destination = args.output / args.device / video.stem
        log = args.output / f"{args.device}_{video.stem}.log"
        print(f"\n[{label}] 开始识别\n日志：{log.resolve()}", flush=True)
        try:
            run_logged([sys.executable, "-X", "utf8", "-u", str(ROOT / "main.py"),
                        "--video", str(video.resolve()), "--output", str(destination.resolve()),
                        "--device", args.device], log, label)
        except subprocess.CalledProcessError as error:
            print(f"[{label}] 识别失败，退出码 {error.returncode}；批处理已停止。\n请查看日志：{log.resolve()}",
                  file=sys.stderr, flush=True)
            sys.exit(error.returncode)
        result = json.loads((destination / "result.json").read_text(encoding="utf-8"))
        unmatched = [{key: measurement.get(key) for key in
                      ("standard_value", "standard_unit", "measurement_index", "event_timestamp",
                       "reason", "reason_message", "unmatched_diagnostics")}
                     for measurement in result["measurements"] if measurement["status"] != "matched"]
        metrics = result["metrics"]
        mode = result.get("recognition_mode") or ("speech_events" if metrics["speech_events"] else "visual_candidates")
        candidates = result.get("visual_candidates", [])
        if mode == "visual_candidates":
            outcome = f"稳定视觉候选 {len(candidates)} 段"
            if result.get("unconfirmed_tail"):
                outcome += "，片尾另有未确认读数"
        else:
            outcome = f"称量事件匹配 {metrics['matched_events']}/{metrics['speech_events']}"
        summary.append({"video": video.name, "output": str(destination.resolve()),
                        "recognition_mode": mode, "visual_candidate_count": len(candidates),
                        "unconfirmed_tail": result.get("unconfirmed_tail"),
                        "balance_id": result["balance_id"], "operator_id": result["operator_id"],
                        "warnings": result["warnings"], "unmatched_measurements": unmatched,
                        **result["metrics"]})
        print(json.dumps(summary[-1], ensure_ascii=False), flush=True)
        (args.output / f"summary_{args.device}.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[{label}] 完成，耗时 {time.perf_counter() - video_started:.1f} 秒；"
              f"{outcome}。\n"
              f"结果：{(destination / 'result.json').resolve()}", flush=True)
        for measurement in unmatched:
            timestamp = measurement["event_timestamp"]
            at = f"{timestamp:.2f} 秒" if timestamp is not None else "时间未知"
            message = measurement["reason_message"] or measurement["reason"]
            print(f"[{label}] 未匹配：{measurement['standard_value']} {measurement['standard_unit']} "
                  f"第 {measurement['measurement_index']} 次，语音时间 {at}；{message}", flush=True)
    print(f"\n全部完成：{len(videos)}/{len(videos)} 个视频，总耗时 {time.perf_counter() - batch_started:.1f} 秒。\n"
          f"汇总：{(args.output / f'summary_{args.device}.json').resolve()}", flush=True)
