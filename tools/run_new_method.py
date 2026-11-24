"""Run the experimental CPU preset through the existing recognition CLI."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine" / "balance-baseline"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    video = args.video.resolve()
    if not video.is_file():
        parser.error(f"video does not exist: {video}")

    from release_common import model_paths
    import yaml

    for path in model_paths(ROOT):
        if not path.is_file() or (
            path.suffix in (".pdiparams", ".bin") and path.stat().st_size < 1024
        ):
            parser.error(f"model file missing or still a Git LFS pointer: {path.relative_to(ROOT)}; run git lfs pull")

    ffmpeg = ROOT / "tools" / "ffmpeg"
    env = {**os.environ, "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK": "True",
           "PADDLE_PDX_CACHE_HOME": str(ROOT / "engine" / ".cache" / "paddlex"),
           "PATH": str(ffmpeg) + os.pathsep + os.environ.get("PATH", "")}
    if not all(shutil.which(tool, path=env["PATH"]) for tool in ("ffmpeg", "ffprobe")):
        parser.error("FFmpeg and FFprobe must be on PATH or in tools/ffmpeg")

    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    config = yaml.safe_load((ENGINE / "config/default.yaml").read_text(encoding="utf-8"))
    config["video"]["experimental_audio_windows"] = True
    config["ocr"]["experimental_screen_tracking"] = True
    config_path = output / "new-method.yaml"
    config_path.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
    return subprocess.run(
        [sys.executable, "-X", "utf8", "-u", str(ENGINE / "main.py"),
         "--video", str(video), "--output", str(output), "--config", str(config_path), "--device", "cpu"],
        cwd=ENGINE, env=env,
    ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
