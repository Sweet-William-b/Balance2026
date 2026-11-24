from pathlib import Path


def transcribe(audio, config, device, project_root):
    import time
    started = time.perf_counter()
    print("[ASR] 加载 Whisper 依赖和本地模型……", flush=True)
    import ctranslate2
    from faster_whisper import WhisperModel
    model_path = Path(config["model"])
    if not model_path.is_absolute():
        model_path = project_root / model_path
    if not (model_path / "model.bin").is_file():
        raise FileNotFoundError(f"ASR model missing: {model_path}. Run scripts/download_asr.py.")
    ctranslate2.set_random_seed(0)
    model = WhisperModel(str(model_path), device=device,
                         compute_type="int8" if device == "cpu" else "float16",
                         cpu_threads=config["cpu_threads"])
    print("[ASR] 模型加载完成，正在分析音频和检测语音……", flush=True)
    segments, info = model.transcribe(
        str(audio), language=config["language"], beam_size=config["beam_size"],
        vad_filter=config["vad_filter"], initial_prompt=config["initial_prompt"],
        word_timestamps=True,
    )
    result = []
    print(f"[ASR] 音频长度 {info.duration:.1f} 秒，开始逐段转写。", flush=True)
    for s in segments:
        result.append({"start": s.start, "end": s.end, "text": s.text,
                       "avg_logprob": s.avg_logprob, "no_speech_prob": s.no_speech_prob,
                       "words": [{"start": w.start, "end": w.end, "word": w.word, "probability": w.probability}
                                 for w in (s.words or [])]})
        percent = min(100, s.end / info.duration * 100) if info.duration > 0 else 0
        print(f"[ASR] 已转写至 {s.end:.1f}/{info.duration:.1f} 秒 ({percent:.1f}%) | "
              f"共 {len(result)} 段 | 已耗时 {time.perf_counter() - started:.0f} 秒", flush=True)
    return result, {"language": info.language, "language_probability": info.language_probability,
                    "duration": info.duration}


def transcribe_isolated(audio, config_path, device, project_root, output):
    """Keep Paddle/oneDNN and CTranslate2/OpenMP in separate processes."""
    import json
    import subprocess
    import sys
    subprocess.run([sys.executable, str(Path(__file__).resolve()),
                    "--audio", str(audio), "--config", str(config_path.resolve()),
                    "--device", device, "--project-root", str(project_root),
                    "--output", str(output)], check=True)
    data = json.loads(output.read_text(encoding="utf-8"))
    return data["segments"], data["info"]


if __name__ == "__main__":
    import argparse
    import json
    import yaml
    parser = argparse.ArgumentParser()
    parser.add_argument("--audio", required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--device", choices=("cpu", "cuda"), required=True)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    config = yaml.safe_load(args.config.read_text(encoding="utf-8"))["asr"]
    segments, info = transcribe(args.audio, config, args.device, args.project_root)
    args.output.write_text(json.dumps({"segments": segments, "info": info},
                                     ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
