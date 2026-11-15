"""真实录像识别回归。仅读取原视频；结果写入指定隔离目录，不入业务库。"""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "recognition-api"))
from recognition_api import Recognizer


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--videos", type=Path, default=ROOT / "app-ui/data/files/videos")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    ffmpeg = ROOT / "tools/ffmpeg"
    seen, videos = set(), []
    for path in sorted(args.videos.glob("*.mp4")):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        probe = subprocess.run([str(ffmpeg / "ffprobe.exe"), "-v", "error", "-show_entries",
            "format=duration:stream=codec_type", "-of", "json", str(path)], capture_output=True, check=True)
        meta = json.loads(probe.stdout)
        duration = float(meta.get("format", {}).get("duration", 0))
        if duration > 120 and any(s["codec_type"] == "audio" for s in meta.get("streams", [])):
            videos.append({"path": str(path.resolve()), "sha256": digest, "seconds": duration})
    # 选取报告中三个时长的完整录像；同一素材重复副本只识别一次。
    selected = []
    for target in (272.4, 287.0, 393.6):
        found = next((v for v in videos if abs(v["seconds"] - target) < 1), None)
        if found and found not in selected:
            selected.append(found)
    if not selected:
        raise RuntimeError("没有找到报告对应时长的真实有声录像")
    (args.output / "inputs.json").write_text(json.dumps(selected, ensure_ascii=False, indent=2), encoding="utf-8")
    silent = args.output / "no-audio.mp4"
    subprocess.run([str(ffmpeg / "ffmpeg.exe"), "-hide_banner", "-loglevel", "error", "-i",
        selected[0]["path"], "-c:v", "copy", "-an", "-y", str(silent)], check=True)
    cases = selected + [{"path": str(silent.resolve()), "sha256": hashlib.sha256(silent.read_bytes()).hexdigest(),
                         "seconds": selected[0]["seconds"], "silent": True}]
    recognizer = Recognizer(engine_root=ROOT / "engine", python_exe=ROOT / "python/python.exe",
        ffmpeg_dir=ffmpeg, scratch_root=args.output / "scratch", timeout=1800)
    summary = []
    for index, case in enumerate(cases, 1):
        print(f"开始 {index}/{len(cases)}: {case['seconds']} 秒，silent={case.get('silent', False)}", flush=True)
        output = args.output / f"case-{index}"
        try:
            result = recognizer.recognize(video=case["path"], output=output)
            row = {**case, "ok": True, "metrics": result.raw.get("metrics"),
                   "measurements": result.raw.get("measurements"),
                   "visual_candidates": len(result.raw.get("visual_candidates") or [])}
        except Exception as exc:
            row = {**case, "ok": False, "error": str(exc)}
        summary.append(row)
        (args.output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"完成 {index}: ok={row['ok']}, candidates={row.get('visual_candidates')}, error={row.get('error')}", flush=True)
    return int(any(not r["ok"] for r in summary))


if __name__ == "__main__":
    raise SystemExit(main())
