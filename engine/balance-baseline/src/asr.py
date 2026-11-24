from pathlib import Path


def load_model(config, device, project_root):
    import ctranslate2
    from faster_whisper import WhisperModel
    model_path = Path(config["model"])
    if not model_path.is_absolute():
        model_path = project_root / model_path
    missing = [name for name in ("model.bin", "tokenizer.json") if not (model_path / name).is_file()]
    if missing:
        raise FileNotFoundError(f"ASR model files missing in {model_path}: {', '.join(missing)}")
    ctranslate2.set_random_seed(0)
    return WhisperModel(str(model_path), device=device,
                        compute_type="int8" if device == "cpu" else "float16",
                        cpu_threads=config["cpu_threads"], local_files_only=True)


def segment_record(segment, offset=0):
    return {"start": segment.start + offset, "end": segment.end + offset, "text": segment.text,
            "avg_logprob": segment.avg_logprob, "no_speech_prob": segment.no_speech_prob,
            "words": [{"start": w.start + offset, "end": w.end + offset,
                       "word": w.word, "probability": w.probability} for w in (segment.words or [])]}


def transcribe(audio, config, device, project_root):
    import time
    started = time.perf_counter()
    print("[ASR] 加载 Whisper 依赖和本地模型……", flush=True)
    model = load_model(config, device, project_root)
    print("[ASR] 模型加载完成，正在分析音频和检测语音……", flush=True)
    segments, info = model.transcribe(
        str(audio), language=config["language"], beam_size=config["beam_size"],
        vad_filter=config["vad_filter"], initial_prompt=config["initial_prompt"],
        word_timestamps=True,
    )
    result = []
    print(f"[ASR] 音频长度 {info.duration:.1f} 秒，开始逐段转写。", flush=True)
    for s in segments:
        result.append(segment_record(s))
        percent = min(100, s.end / info.duration * 100) if info.duration > 0 else 0
        print(f"[ASR] 已转写至 {s.end:.1f}/{info.duration:.1f} 秒 ({percent:.1f}%) | "
              f"共 {len(result)} 段 | 已耗时 {time.perf_counter() - started:.0f} 秒", flush=True)
    return result, {"language": info.language, "language_probability": info.language_probability,
                    "duration": info.duration}


def retry_clips(audio, config, device, project_root, windows):
    from faster_whisper.audio import decode_audio
    if __package__:
        from .event_parser import parse_events
    else:
        from event_parser import parse_events
    waveform = decode_audio(audio, sampling_rate=16000)
    model = load_model(config, device, project_root)
    clips = []
    for start, end in windows:
        first, last = round(start * 16000), round(end * 16000)
        if last <= first or first >= len(waveform):
            clips.append([])
            continue
        def decode(prompt):
            segments, _ = model.transcribe(
                waveform[first:last], language=config["language"], beam_size=config["beam_size"],
                temperature=0, condition_on_previous_text=False, word_timestamps=True,
                initial_prompt=prompt, hotwords="克，毫克，第一次称量，第二次称量，第三次称量",
            )
            return [segment_record(segment, first / 16000) for segment in segments]

        primary = decode("克。毫克。称量。")
        parser_args = (config["merge_gap_seconds"], config["min_event_seconds"])
        if not parse_events(primary, *parser_args):
            secondary = decode("这是一段天平校验记录。十克第一次称量。")
            if len(parse_events(secondary, *parser_args)) == 1:
                secondary[0]["previous_short_transcript"] = primary
                primary = secondary
        clips.append(primary)
    return clips


def transcribe_isolated(audio, config_path, device, project_root, output, *, windows_path=None):
    """Keep Paddle/oneDNN and CTranslate2/OpenMP in separate processes."""
    import json
    import subprocess
    import sys
    command = [sys.executable, str(Path(__file__).resolve()),
               "--audio", str(audio), "--config", str(config_path.resolve()),
               "--device", device, "--project-root", str(project_root),
               "--output", str(output)]
    if windows_path is not None:
        command += ["--windows", str(windows_path)]
    subprocess.run(command, check=True)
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
    parser.add_argument("--windows", type=Path)
    args = parser.parse_args()
    config = yaml.safe_load(args.config.read_text(encoding="utf-8"))["asr"]
    if args.windows:
        windows = json.loads(args.windows.read_text(encoding="utf-8"))
        segments, info = retry_clips(args.audio, config, args.device, args.project_root, windows), {}
    else:
        segments, info = transcribe(args.audio, config, args.device, args.project_root)
    args.output.write_text(json.dumps({"segments": segments, "info": info},
                                     ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
