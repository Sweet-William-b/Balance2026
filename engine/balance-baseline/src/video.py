import json
import shutil
import subprocess
from pathlib import Path
import cv2
import time


def metadata(path):
    if not shutil.which("ffprobe") or not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg/ffprobe not found; activate the Conda environment.")
    data = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration:format_tags:stream=index,codec_type,width,height,r_frame_rate:stream_tags", "-of", "json", str(path)
    ]))
    video = next((s for s in data["streams"] if s["codec_type"] == "video"), None)
    if video is None:
        raise ValueError("Input has no video stream")
    return {"duration": float(data["format"]["duration"]), "width": video["width"],
            "height": video["height"],
            "has_audio": any(s["codec_type"] == "audio" for s in data["streams"]),
            "time_tags": {"format": data["format"].get("tags", {}),
                          "streams": [{"index": s["index"], "codec_type": s["codec_type"],
                                       "tags": s.get("tags", {})} for s in data["streams"]]}}


def sample_frames(path, sample_fps, max_seconds=None, timings=None):
    if sample_fps <= 0:
        raise ValueError("sample_fps must be positive")
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise ValueError(f"Cannot open video: {path}")
    fps = cap.get(cv2.CAP_PROP_FPS)
    if fps <= 0:
        cap.release()
        raise ValueError("Video has no valid frame rate")
    index, next_t = 0, 0.0
    started = time.perf_counter()
    decode_seconds = 0.0
    try:
        while cap.grab():
            timestamp = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
            if timestamp <= 0 and index > 0:
                timestamp = index / fps
            index += 1
            if max_seconds is not None and timestamp >= max_seconds:
                break
            if timestamp + 1e-6 < next_t:
                continue
            ok, frame = cap.retrieve()
            if not ok:
                raise RuntimeError(f"Video decoding failed at {timestamp:.3f}s")
            decode_seconds += time.perf_counter() - started
            started = None
            yield timestamp, frame
            started = time.perf_counter()
            next_t += 1 / sample_fps
    finally:
        if started is not None:
            decode_seconds += time.perf_counter() - started
        if timings is not None:
            timings["decode_seconds"] = decode_seconds
        cap.release()


def extract_audio(video, destination, max_seconds=None):
    command = ["ffmpeg", "-v", "error", "-y", "-i", str(video)]
    if max_seconds is not None:
        command += ["-t", str(max_seconds)]
    command += ["-vn", "-ac", "1", "-ar", "16000", str(destination)]
    subprocess.run(command, check=True)
    return Path(destination)
