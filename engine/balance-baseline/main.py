"""MP4 -> automatic display ROI + robust plateaus + timed speech events."""
import argparse
import csv
from contextlib import ExitStack
from src.json_utils import dumps as json_dumps
import math
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parent
CACHE = ROOT.parent / ".cache"
(CACHE / "tmp").mkdir(parents=True, exist_ok=True)
for name, subdir in (
    ("PADDLE_PDX_CACHE_HOME", "paddlex"), ("HF_HOME", "huggingface"),
    ("MODELSCOPE_CACHE", "modelscope"), ("XDG_CACHE_HOME", ""),
    ("TMPDIR", "tmp"), ("PIP_CACHE_DIR", "pip"), ("PYTHONPYCACHEPREFIX", "pycache"),
):
    os.environ.setdefault(name, str(CACHE / subdir))
os.environ.setdefault("PADDLE_PDX_MODEL_SOURCE", "bos")


def write_json(path, data):
    path.write_text(json_dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def progress(message):
    print(f"[{time.strftime('%H:%M:%S')}] {message}", flush=True)


def retry_profile_reading(ocr, crop, items, config, min_height_ratio, max_left_ratio, allow_decimal_recovery=True):
    from src.digit_geometry import lcd_decimal_position
    from src.reading_parser import candidates

    numbers = candidates(items, config["min_confidence"], config["unit_min_confidence"],
                         allow_unitless_integer=True)
    numbers = [r for r in numbers
               if sum(c.isdigit() for c in r["display_value"]) >= 3
               and r["number_bbox"][0] < crop.shape[1]*max_left_ratio
               and r["number_bbox"][3]-r["number_bbox"][1] > crop.shape[0]*min_height_ratio]
    if not numbers:
        return None
    anchor = max(numbers, key=lambda r: (r["number_bbox"][3]-r["number_bbox"][1], r["confidence"]))
    if not anchor["display_decimal_places"] and not allow_decimal_recovery:
        return None
    alternative = ocr.reread_display_line(crop, 1.0, anchor["number_bbox"], anchor, items)
    if not alternative or not alternative["unit"] or not alternative["display_decimal_places"]:
        return None
    earlier, later = anchor["display_value"], alternative["display_value"]
    if (earlier.replace(".", "") != later.replace(".", "")
            or (anchor["display_decimal_places"] and earlier != later)
            or (anchor["unit"] and anchor["unit"] != alternative["unit"])):
        return None
    if not anchor["display_decimal_places"]:
        digit_count = sum(c.isdigit() for c in earlier)
        if lcd_decimal_position(crop, anchor["number_bbox"], digit_count) != (
                digit_count - alternative["display_decimal_places"]):
            return None
    return alternative


def global_scan_interval(video_config, identities, active, last_reading_at, timestamp, scene_changed):
    normal = 1 / video_config["global_fps"]
    identity_ready = all(identities.values()) or timestamp >= video_config.get("identity_scan_seconds", float("inf"))
    if (active and identity_ready and not scene_changed
            and timestamp - last_reading_at <= 1 / video_config["sample_fps"] + 0.1):
        return max(normal, video_config.get("tracked_global_interval_seconds", normal))
    return normal


def needs_gray_retry(reading, last_unit, unit_at, timestamp, config):
    recent_unit = (config.get("roi_detection_interval_seconds", 0) > 0 and last_unit
                   and timestamp - unit_at <= config["unit_memory_seconds"])
    return (reading is None or "." not in reading["corrected_ocr"]
            or (reading["unit"] is None and not recent_unit))


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--config", type=Path,
                        help="Explicit config; by default CPU uses the shared production preset")
    parser.add_argument("--max-seconds", type=float, help="Short smoke test; omit for the complete video")
    parser.add_argument("--skip-asr", action="store_true", help="Visual-only diagnostic")
    parser.add_argument("--expected-operator", default=None,
                        help="Expected operator card code, e.g. JY001")
    parser.add_argument("--identity-window", type=float, default=30.0,
                        help="Seconds at the beginning used to mark an unverified operator")
    args = parser.parse_args()
    if not args.video.is_file():
        parser.error("Video file does not exist")
    if args.max_seconds is not None and args.max_seconds <= 0:
        parser.error("--max-seconds must be positive")
    if args.identity_window is not None and args.identity_window <= 0:
        parser.error("--identity-window must be positive")
    return args


def prepare_device(device):
    if device == "cpu":
        os.environ["CUDA_VISIBLE_DEVICES"] = ""
        return
    os.environ.setdefault("CUDA_VISIBLE_DEVICES", "0")
    # The GPU wheel's runtime libraries live inside this Conda environment.
    site = Path(sys.prefix) / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}" / "site-packages"
    dirs = sorted(site.glob("nvidia/*/lib")) + [site / "paddle/libs"]
    current = os.environ.get("LD_LIBRARY_PATH", "").split(":")
    missing = [str(p) for p in dirs if p.is_dir() and str(p) not in current]
    if missing:
        os.environ["LD_LIBRARY_PATH"] = ":".join(missing + [p for p in current if p])
        os.execv(sys.executable, [sys.executable, *sys.argv])


def run(args):
    with ExitStack() as resources:
        return run_recognition(args, resources)


def run_recognition(args, resources):
    wall_started = time.perf_counter()
    progress(f"开始处理：{args.video.name}；设备：{args.device}。正在加载识别依赖……")
    prepare_device(args.device)
    from src.runtime_config import load_runtime_config
    config = load_runtime_config(ROOT / "config", args.device, args.config)
    affinity = resources.enter_context(ExitStack())
    performance_cpu_count = 0
    if (args.device == "cpu" and config["ocr"].get("prefer_performance_cores", False)
            and not config["asr"].get("parallel_with_vision", False)):
        from src.cpu_affinity import prefer_performance_cores
        performance_cpu_count = affinity.enter_context(prefer_performance_cores(config["ocr"]["cpu_threads"]))
        if performance_cpu_count:
            progress(f"视觉识别使用 Windows 性能核，共 {performance_cpu_count} 个逻辑处理器。")
    import cv2
    import numpy as np
    from src.video import metadata, sample_frames, extract_audio
    from src.offline_models import load_paddleocr
    load_paddleocr()
    from src.ocr import OCR
    from src.image_io import write_image
    from src.reading_parser import (attach_current_unit, attach_unit_items, box_union,
                                    candidates, parse_reading, prefer_reading)
    from src.display_locator import DisplayLocator, iou
    from src.digit_geometry import lcd_decimal_position
    from src.display_strategy import (attach_variant_unit, color_display_unstable, compact_input_profile,
                                      compact_proposal, extend_display_line, preprocess_crop)
    from src.id_recognizer import CardIdentityRecognizer
    from src.range_units import RangeUnitEvidence, weighing_groups
    from src.stability import StabilityDetector
    from src.event_parser import parse_events
    from src.matcher import accept_audio_retries, audio_retry_indices, flag_unresolved_audio_conflicts, match_events
    from src.time_origin import resolve_time_origin, annotate_times

    started = time.perf_counter()
    config["ocr"].setdefault("compact_max_short_side", 400)
    display_recovery = config["ocr"].get("experimental_display_recovery", False)
    profiles = None
    if config["ocr"].get("experimental_screen_profiles", False):
        from src.screen_profiles import ScreenProfiles
        profiles = ScreenProfiles()
    fps, global_fps = config["video"]["sample_fps"], config["video"]["global_fps"]
    if not (0 < global_fps <= fps):
        raise ValueError("Require 0 < global_fps <= sample_fps")
    if config["stability"]["window_seconds"] <= 0 or config["stability"]["stable_seconds"] < 0:
        raise ValueError("Invalid stability window duration")
    progress("[1/5] 读取视频信息……")
    meta = metadata(args.video)
    duration = meta["duration"]
    if args.max_seconds is not None:
        duration = min(duration, args.max_seconds)
    progress(f"视频全长 {meta['duration']:.1f} 秒；本次处理 {duration:.1f} 秒；"
             f"音轨：{'有' if meta['has_audio'] else '无'}。")
    if not args.skip_asr and meta["has_audio"]:
        path = Path(config["asr"]["model"])
        path = path if path.is_absolute() else ROOT / path
        if not (path / "model.bin").is_file():
            raise FileNotFoundError(f"ASR model missing: {path}; run scripts/download_asr.py")
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    for name in ("debug", "detected_rois"):
        (out / name).mkdir(exist_ok=True)
    effective_config_path = out / "config.json"
    write_json(effective_config_path, config)

    segments, asr_info, asr_seconds = [], {}, 0.0
    dense_windows = []
    range_windows = []
    audio = None
    if (args.device == "cpu" and config["video"].get("experimental_audio_windows", False)
            and not args.skip_asr and meta["has_audio"]):
        from src.asr import transcribe_isolated
        affinity.close()
        asr_started = time.perf_counter()
        progress("[ASR] 实验：预读原始音轨，确定密集视觉识别区间。")
        audio = extract_audio(args.video, out / "debug/audio.wav", args.max_seconds)
        segments, asr_info = transcribe_isolated(audio, effective_config_path, args.device, ROOT,
                                                out / "debug/asr_worker.json")
        asr_seconds = time.perf_counter() - asr_started
        early_events = parse_events(segments, config["asr"]["merge_gap_seconds"], config["asr"]["min_event_seconds"])
        if early_events:
            before = config["video"].get("audio_ocr_before_seconds", config["matching"]["before_seconds"])
            after = config["video"].get("audio_ocr_after_seconds", max(12, config["matching"]["after_seconds"]))
            dense_windows = [(max(0, event["timestamp"] - before), min(duration, event["timestamp"] + after))
                             for event in early_events]
            write_json(out / "debug/experimental_ocr_windows.json", dense_windows)
            if config["video"].get("fixed_range_triplets", False):
                range_windows = weighing_groups(early_events, before, after)
                write_json(out / "debug/fixed_range_windows.json", range_windows)
        if performance_cpu_count:
            performance_cpu_count = affinity.enter_context(prefer_performance_cores(config["ocr"]["cpu_threads"]))

    progress("[2/5] 加载全图 OCR 模型，首次初始化可能较慢……")
    model_started = time.perf_counter()
    ocr = OCR(config["ocr"], args.device)
    progress("[2/5] 加载局部读数 OCR 模型……")
    roi_ocr = OCR({**config["ocr"], "recognition_model": config["ocr"]["roi_recognition_model"],
                   "recognition_min_width": config["ocr"].get("roi_recognition_min_width")}, args.device)
    model_seconds = time.perf_counter() - model_started
    locator = DisplayLocator(config["locator"])
    ids = CardIdentityRecognizer(config["identity"]["patterns"], config["identity"]["min_votes"])
    detector = StabilityDetector(config["stability"], fps)
    ocfg = config["ocr"]
    screen_tracker = None
    if (args.device == "cpu" and ocfg.get("experimental_screen_tracking", False)
            and not compact_input_profile((meta["height"], meta["width"]), ocfg)):
        from src.screen_tracker import ScreenTracker
        screen_tracker = ScreenTracker(minimum_correlation=.94)
        progress("实验性方案：当前帧屏幕跟踪与文字框复用。")
    last_global, last_image, last_fallback = -float("inf"), -float("inf"), -float("inf")
    last_unit, unit_at, previous_track = None, -float("inf"), None
    compact_track = None
    display_modes = {}
    proposal_attempts = {}
    last_enhanced_retry = -float("inf")
    last_line_retry = -float("inf")
    recent_decimal = None
    fractional_tracks = set()
    last_reading_at, global_image = -float("inf"), None
    last_probe = -float("inf")
    range_units = RangeUnitEvidence(range_windows)
    profile_counts = {}
    unit_absent_skips = 0
    last_profile_fallback = -float("inf")
    rows, global_calls, roi_calls = [], 0, 0
    timings = {}
    gray_seconds, gray_calls, write_seconds = 0.0, 0, 0.0
    expected_operator = (args.expected_operator or "").strip().upper()
    identity_status = "not_checked" if not expected_operator else "unverified"
    video_operator_no = None
    visual_started = time.perf_counter()
    last_progress = visual_started - 5
    progress("[3/5] 开始逐帧 OCR 和稳定示值检测；百分比仅表示视频画面处理进度。")
    fields = ["timestamp", "roi", "track_id", "raw_ocr", "corrected_ocr", "value", "unit",
              "display_value", "display_decimal_places", "value_g", "resolution_g",
              "unit_source", "stable", "stable_value_g", "stable_display_value",
              "inlier", "confidence", "ocr_variant", "reading_issue", "stability_reset_reason",
              "datetime", "time_source", "time_precision", "time_status", "unitless_display_value"]
    track_gray_digits = bool(dense_windows and config["matching"].get("track_gray_unit_confirmation"))
    with (out / "debug/raw_ocr.jsonl").open("w", encoding="utf-8") as raw_file, \
            (out / "timeline.csv").open("w", encoding="utf-8-sig", newline="") as timeline:
        writer = csv.DictWriter(timeline, fieldnames=fields)
        writer.writeheader()
        timeline.flush()
        last_timeline_flush = 0.0
        for timestamp, frame in sample_frames(args.video, fps, args.max_seconds, timings):
            debug = {"timestamp": timestamp}
            dense = (not dense_windows or timestamp < config["video"]["identity_scan_seconds"]
                     or any(start <= timestamp <= end for start, end in dense_windows)
                     or (expected_operator and not ids.result().get("operator_id")))
            probe_interval = 4 if display_recovery else 2
            read_local = dense or timestamp - last_probe >= probe_interval - 1e-6
            screen_sample = profiles.sample(frame, timestamp, read_digits=read_local,
                                            track_gray_digits=track_gray_digits) if profiles else None
            native_lcd = screen_sample is not None and screen_sample.profile == "gray_lcd"
            if (track_gray_digits and native_lcd and (screen_sample.unit_state == "absent"
                    or (screen_sample.unit_state == "visible" and screen_sample.reading
                        and screen_sample.reading["unit"]))):
                read_local = True
            color_lcd = screen_sample is not None and screen_sample.profile == "color_touchscreen"
            black_lcd = screen_sample is not None and screen_sample.profile == "black_bright"
            routed_screen = native_lcd or color_lcd or black_lcd
            if screen_sample is not None:
                mode_name = screen_sample.profile
                profile_counts[mode_name] = profile_counts.get(mode_name, 0) + 1
                debug.update(screen_profile=mode_name, screen_region=screen_sample.box,
                             unit_visibility=screen_sample.unit_state, sign_indicator=screen_sample.sign_indicator)
            active_id = locator.active["id"] if locator.active else None
            shift = None
            if (screen_tracker is not None and active_id is not None
                    and timestamp - roi_ocr.detected_at < 10):
                shift = screen_tracker.shift(frame, active_id)
            thumbnail = cv2.cvtColor(cv2.resize(frame, (64, 64)), cv2.COLOR_BGR2GRAY)
            scene_changed = global_image is not None and float(cv2.absdiff(thumbnail, global_image).mean()) > config["video"].get("scene_change_threshold", 8.0)
            scan_config = config["video"]
            if expected_operator and not ids.result().get("operator_id"):
                scan_config = {**scan_config, "identity_scan_seconds": float("inf")}
            global_interval = global_scan_interval(scan_config, ids.result(), locator.active is not None,
                                                   last_reading_at, timestamp, scene_changed)
            identity_pending = timestamp < scan_config["identity_scan_seconds"] and not all(ids.result().values())
            if identity_pending and any(
                    record["frames"] == 1 and 0 < timestamp-record["first_seen"] <= 1.0
                    for kind, values in ids.evidence.items() if not ids.result()[kind]
                    for record in values.values()):
                global_interval = min(global_interval, .95/fps)
            if (shift is not None and timestamp >= scan_config["identity_scan_seconds"]
                    and (not display_recovery or timestamp-last_reading_at <= 2/fps)):
                global_interval = max(global_interval, scan_config["tracked_global_interval_seconds"])
            if (display_recovery and not identity_pending and timestamp >= 6 and not scene_changed
                    and (not expected_operator or identity_status == "matched")):
                recent = locator.active and timestamp-last_reading_at <= 2/fps
                global_interval = max(global_interval, 10.0 if recent or shift is not None else 3.0)
            if not dense:
                global_interval = max(global_interval, 10.0 if display_recovery else 5.0)
            if (config["video"].get("silent_tracked_global_interval_seconds") and not meta["has_audio"]
                    and not identity_pending and not scene_changed and locator.active
                    and timestamp-last_reading_at <= 2/fps):
                global_interval = max(global_interval, config["video"]["silent_tracked_global_interval_seconds"])
            global_reading = None
            if (timestamp + 1e-6 >= last_global + global_interval
                    and (not routed_screen or identity_pending)):
                items = ocr.read(frame)
                global_calls += 1
                found = candidates(items, ocfg["min_confidence"], ocfg["unit_min_confidence"], allow_unitless_integer=True)
                found = [c for c in found if c["unit"] or any(ch in c["raw_ocr"] for ch in ".,")
                         or (len(c["display_value"].lstrip("+-")) >= ocfg.get("integer_proposal_min_digits", 4)
                             and c["number_bbox"][2] - c["number_bbox"][0] >= 2 * (c["number_bbox"][3] - c["number_bbox"][1]))
                         or (locator.active and iou(c["number_bbox"], locator.active["bbox"]) >= config["locator"]["association_iou"])]
                ids.observe(items, timestamp)
                if expected_operator:
                    found_operator = ids.result().get("operator_id")
                    if found_operator:
                        video_operator_no = found_operator
                        if found_operator != expected_operator:
                            progress(
                                f"[OPERATOR_MISMATCH] 视频人员编号 {found_operator} "
                                f"与登录人员编号 {expected_operator} 不一致，已中止识别。")
                            raise SystemExit(4)
                        identity_status = "matched"
                locator.observe(found, timestamp, frame.shape)
                if display_recovery and locator.active:
                    observed = locator.active["candidate"]
                    if locator.active["last"] == timestamp and observed.get("unit"):
                        global_reading = observed
                debug.update(global_ocr=items, global_candidates=found)
                last_global = timestamp
                global_image = thumbnail
            roi = locator.roi(frame.shape)
            compact_display = False
            if roi is not None:
                anchor_reading = locator.active["candidate"]
                if (compact_input_profile(frame.shape, ocfg)
                        and proposal_attempts.get(locator.active["id"], 0) >= ocfg.get("compact_probe_samples", 2)
                        and compact_proposal(anchor_reading, ocfg)):
                    compact_track = locator.active["id"]
                compact_display = compact_track == locator.active["id"] and compact_input_profile(frame.shape, ocfg)
                if compact_display:
                    bounds = locator.active["extent"]
                    # Tight, native-resolution OCR avoids nearby labels and
                    # interpolation damage on large LCD digits. No value is inferred.
                    roi[1] = max(0, int(bounds[1]))
                    roi[3] = min(frame.shape[0], int(bounds[3] + 1))
            track_id = locator.active["id"] if locator.active else None
            if routed_screen:
                track_id = -(2000000 if black_lcd else 1000000 if color_lcd else 0)-profiles.serial
                roi = screen_sample.box
            previous_range = range_units.key
            range_unit = range_units.at(timestamp, track_id)
            if range_units.key != previous_range:
                last_unit, unit_at = None, -float("inf")
            if track_id != active_id:
                shift = None
            if track_id != previous_track:
                detector.reset()
                last_unit, unit_at = None, -float("inf")
                previous_track = track_id
                recent_decimal = None
                last_line_retry = -float("inf")
            if locator.active and locator.active["candidate"]["unit"] and locator.active["last"] == timestamp:
                last_unit, unit_at = locator.active["candidate"]["unit"], timestamp
            selected, local, variant, crop = None, [], "none", None
            unstable_marker = bool(screen_sample and screen_sample.unstable_marker)
            if native_lcd and read_local:
                last_probe = timestamp
                if screen_sample.unit_state == "absent":
                    unit_absent_skips += 1
                    unstable_marker = True
                elif screen_sample.unit_state == "visible":
                    selected = screen_sample.reading
                    if ((selected is None or selected["unit"] is None)
                            and not (selected and range_unit) and timestamp-last_profile_fallback >= 1):
                        x1, y1, x2, y2 = roi
                        crop = frame[y1:y1+round(.69*(y2-y1)), x1:x2]
                        mode, scale = "color", 1.0
                        local = roi_ocr.read(crop)
                        roi_calls += 1
                        last_profile_fallback = timestamp
                        options = candidates(local, ocfg["min_confidence"], ocfg["unit_min_confidence"])
                        options = [item for item in options if item["display_decimal_places"] and item["unit"]]
                        if selected and not selected["unit"]:
                            agreed = [item for item in options if item["display_value"] == selected["display_value"]]
                            if agreed:
                                chosen = max(agreed, key=lambda item: item["confidence"])
                                selected = {**selected, **parse_reading(selected["display_value"], chosen["unit"]),
                                            "unit_recognition_source": "lcd_profile_local_ocr"}
                        if selected is None and options:
                            selected = max(options, key=lambda item: item["confidence"])
                    if selected and selected["unit"]:
                        if range_unit and range_unit != selected["unit"]:
                            debug["range_unit_conflict"] = {"observed": selected["unit"], "confirmed": range_unit}
                            selected = None
                            unit_source = "unknown"
                        else:
                            unit_source = selected.get("unit_recognition_source", "ocr")
                            range_units.observe(selected["unit"], timestamp)
                    if selected and not selected["unit"] and range_unit:
                        raw = selected["raw_ocr"]
                        selected = {**selected, **parse_reading(selected["display_value"], range_unit), "raw_ocr": raw}
                        unit_source = "confirmed_fixed_range"
                    if selected:
                        variant = ("lcd_segments_current_pixels" if selected is screen_sample.reading
                                   else "lcd_profile_local_ocr")
                if selected is None or selected["unit"] is None:
                    unit_source = "unknown"
            elif black_lcd and read_local:
                last_probe = timestamp
                unit_source = "unknown"
                if screen_sample.unit_state == "absent":
                    unstable_marker = True
                    unit_absent_skips += 1
                else:
                    crop = screen_sample.crop
                    mode, scale = "inverted_black_display", 1.0
                    local = roi_ocr.read_tracked(crop, timestamp, roi, scale, track_id)
                    roi_calls += 1
                    options = candidates(local, ocfg["min_confidence"], ocfg["unit_min_confidence"])
                    options = [r for r in options if r["unit"] and r["display_decimal_places"]
                               and r["number_bbox"][0] < crop.shape[1]*.40
                               and r["number_bbox"][3]-r["number_bbox"][1] > crop.shape[0]*.29]
                    if not options and timestamp-last_profile_fallback >= 1:
                        last_profile_fallback = timestamp
                        retry = retry_profile_reading(roi_ocr, crop, local, ocfg, .29, .40)
                        if retry is not None:
                            options = [retry]
                    if options:
                        selected = max(options, key=lambda r: (r["number_bbox"][2]-r["number_bbox"][0], r["confidence"]))
                        unit_source = "black_display_current_ocr"
                        variant = mode
            elif color_lcd and read_local and not unstable_marker:
                x1, y1, x2, y2 = roi
                crop = frame[y1:y2, x1:x2]
                mode, scale = "color", 1.0
                local = roi_ocr.read_tracked(crop, timestamp, roi, scale, track_id)
                roi_calls += 1
                last_probe = timestamp
                options = candidates(local, ocfg["min_confidence"], ocfg["unit_min_confidence"])
                options = [item for item in options if item["display_decimal_places"] and item["unit"]]
                if not options:
                    # A unit-only miss must not create scheduled gaps in an otherwise stable display.
                    allow_decimal_recovery = timestamp-last_profile_fallback >= 1
                    if allow_decimal_recovery:
                        last_profile_fallback = timestamp
                    retry = retry_profile_reading(roi_ocr, crop, local, ocfg, .18, .70, allow_decimal_recovery)
                    debug["color_display_line_retry"] = retry
                    if retry is not None:
                        options = [retry]
                unit_source = "unknown"
                if options:
                    selected = max(options, key=lambda item: (item["number_bbox"][3]-item["number_bbox"][1],
                                                               item["confidence"]))
                    unit_source = selected.get("unit_recognition_source", "ocr")
                    range_units.observe(selected["unit"], timestamp)
                    variant = "color_readout_local_ocr"
            elif roi is not None and read_local and not unstable_marker and not routed_screen:
                x1, y1, x2, y2 = roi
                crop = frame[y1:y2, x1:x2]
                mode, scale = display_modes.get(track_id, ("color", 1.0)) if compact_display else ("color", ocfg["roi_scale"])
                enlarged = preprocess_crop(crop, mode, scale, ocfg)
                local = roi_ocr.read_tracked(enlarged, timestamp, roi, scale, track_id,
                                            force_detection=scene_changed and shift is None,
                                            allow_unitless=bool(last_unit and timestamp-unit_at <= 2/fps),
                                            geometry_shift=shift)
                roi_calls += 1
                last_probe = timestamp
                local_candidates = candidates(local, ocfg["min_confidence"], ocfg["unit_min_confidence"], allow_unitless_integer=True)
                # Rank against the automatically discovered numeric anchor, not a fixed image location.
                anchor = locator.active["bbox"]
                def rank(c):
                    box = c["number_bbox"]
                    cx, cy = (box[0]+box[2])/2/scale+x1, (box[1]+box[3])/2/scale+y1
                    return abs(cx-(anchor[0]+anchor[2])/2) + abs(cy-(anchor[1]+anchor[3])/2)
                if local_candidates:
                    selected = min(local_candidates, key=rank)
                    variant = mode
                if display_recovery and not compact_display:
                    def local_to_roi(box):
                        return [(p-origin)*scale for p, origin in zip(box, (x1, y1, x1, y1))]
                    anchor_box = local_to_roi(anchor)
                    expected = sum(ch.isdigit() for ch in locator.active["candidate"]["display_value"])
                    digits = sum(ch.isdigit() for ch in selected["display_value"]) if selected else 0
                    if global_reading and global_reading["display_decimal_places"] and (
                            selected is None or digits < expected or not selected["display_decimal_places"]):
                        selected = {**global_reading, "bbox": local_to_roi(global_reading["bbox"]),
                                    "number_bbox": local_to_roi(global_reading["number_bbox"]),
                                    "unit_recognition_source": "full_frame_current_pixels"}
                        variant = "full_frame_current_pixels"
                    elif ((selected is None or (not selected["unit"] and not range_unit) or digits < expected)
                          and timestamp-last_line_retry >= ocfg["fallback_interval_seconds"]-1/fps):
                        box = anchor_box if selected is None else selected["number_bbox"]
                        if selected is None or digits < expected:
                            box = box_union(box, anchor_box)
                        box = extend_display_line(box, local)
                        before = roi_ocr.recognition_calls
                        alternative = roi_ocr.reread_display_line(crop, scale, box, selected, local)
                        roi_calls += roi_ocr.recognition_calls - before
                        last_line_retry = timestamp
                        debug["line_retry"] = alternative
                        if alternative and prefer_reading(selected, alternative):
                            selected, variant = alternative, "display_line_current_pixels"
                duplicate_gray = mode != "color" and abs(roi_ocr.detected_at - timestamp) < 1e-6
                gray_needed = needs_gray_retry(selected, last_unit, unit_at, timestamp, ocfg)
                gray_interval = ocfg["fallback_interval_seconds"]
                if display_recovery and not compact_display:
                    recent_unit = last_unit and timestamp-unit_at <= ocfg["unit_memory_seconds"]
                    gray_needed = selected is None or (not selected["unit"] and not (recent_unit or range_unit))
                    gray_interval *= 2.5
                if (not duplicate_gray and gray_needed and timestamp - last_fallback >= gray_interval
                        and "line_retry" not in debug):
                    gray = cv2.cvtColor(enlarged, cv2.COLOR_BGR2GRAY)
                    gray_started = time.perf_counter()
                    fallback = roi_ocr.read(cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR))
                    gray_seconds += time.perf_counter() - gray_started
                    gray_calls += 1
                    roi_calls += 1
                    found = candidates(fallback, ocfg["min_confidence"], ocfg["unit_min_confidence"], allow_unitless_integer=True)
                    debug["gray_ocr"] = fallback
                    if found:
                        alternative = min(found, key=rank)
                        if prefer_reading(selected, alternative):
                            selected, local, variant = alternative, fallback, "gray"
                            roi_ocr.remember_regions(fallback, timestamp, roi, scale, track_id)
                        elif (selected["unit"] is None and alternative["unit"] is not None
                              and iou(selected["number_bbox"], alternative["number_bbox"]) >= config["locator"]["association_iou"]):
                            selected = attach_current_unit(selected, alternative)
                    if display_recovery and not compact_display:
                        selected = attach_unit_items(selected, fallback, ocfg["unit_min_confidence"])
                    last_fallback = timestamp
                expected_digits = sum(ch.isdigit() for ch in locator.active["candidate"]["display_value"])
                incomplete_digits = (selected is not None and selected["value"] != 0
                                     and sum(ch.isdigit() for ch in selected["display_value"]) < expected_digits)
                if (compact_display and (incomplete_digits or needs_gray_retry(selected, last_unit, unit_at, timestamp, ocfg))
                        and timestamp - last_enhanced_retry >= ocfg["fallback_interval_seconds"]):
                    unit_evidence = [(selected, scale, mode)] if selected and selected.get("unit") else []
                    for retry_mode, retry_scale in ocfg.get("compact_retry_modes", (("color", 1.0), ("sharp", 1.0), ("color", 2.0), ("gray", 3.0), ("bold", 3.0), ("threshold", 2.0))):
                        if (retry_mode == mode and retry_scale == scale
                                and abs(roi_ocr.detected_at - timestamp) < 1e-6):
                            continue  # Same pixels were already fully detected/recognized this sample.
                        retry_image = preprocess_crop(crop, retry_mode, retry_scale, ocfg)
                        retry_items = roi_ocr.read(retry_image)
                        roi_calls += 1
                        debug.setdefault("enhanced_retries", []).append(dict(mode=retry_mode, scale=retry_scale, items=retry_items))
                        options = candidates(retry_items, ocfg["min_confidence"], ocfg["unit_min_confidence"], allow_unitless_integer=True)
                        # Compare coordinates in the same scale before ranking.
                        saved_scale = scale
                        scale = retry_scale
                        alternative = min(options, key=rank) if options else None
                        scale = saved_scale
                        if alternative is not None and alternative.get("unit"):
                            unit_evidence.append((alternative, retry_scale, retry_mode))
                            if (selected and "." in selected["corrected_ocr"] and not selected.get("unit")
                                    and sum(ch.isdigit() for ch in selected["display_value"]) >= expected_digits):
                                fused = attach_variant_unit(selected, alternative, retry_scale, scale,
                                                            config["locator"]["association_iou"])
                                if fused.get("unit"):
                                    selected = {**fused, "unit_recognition_source": f"{retry_mode}_current_unit"}
                                    debug["current_unit_variant"] = dict(mode=retry_mode, scale=retry_scale, reading=alternative)
                                    break
                        if (alternative is not None and "." in alternative["corrected_ocr"]
                                and sum(ch.isdigit() for ch in alternative["display_value"]) >= expected_digits
                                and prefer_reading(selected, alternative)):
                            selected, local, mode, scale = alternative, retry_items, retry_mode, retry_scale
                            variant = retry_mode
                            display_modes[track_id] = (retry_mode, retry_scale)
                            roi_ocr.remember_regions(local, timestamp, roi, scale, track_id)
                            for unit_reading, unit_scale, unit_mode in unit_evidence:
                                fused = attach_variant_unit(selected, unit_reading, unit_scale, scale,
                                                            config["locator"]["association_iou"])
                                if fused.get("unit") and not selected.get("unit"):
                                    selected = {**fused, "unit_recognition_source": f"{unit_mode}_current_unit"}
                                    debug["current_unit_variant"] = dict(mode=unit_mode, scale=unit_scale, reading=unit_reading)
                            if selected.get("unit") or (last_unit and timestamp - unit_at <= ocfg["unit_memory_seconds"]):
                                break
                    last_enhanced_retry = timestamp
                if (compact_display and selected and selected["value"] != 0
                        and sum(ch.isdigit() for ch in selected["display_value"]) < expected_digits):
                    debug["rejected_incomplete_digits"] = selected
                    selected = None
                if (display_recovery and not compact_display and selected
                        and not selected["display_decimal_places"] and selected["value"] != 0):
                    digits = selected["display_value"].lstrip("+-")
                    box = [coordinate/scale for coordinate in selected["number_bbox"]]
                    dot = lcd_decimal_position(crop, box, len(digits))
                    if dot is not None:
                        signature = (track_id, len(digits), dot)
                        confirmation_gap = max(.8, ocfg["fallback_interval_seconds"] + .5/fps)
                        confirmed = (recent_decimal and recent_decimal[0] == signature
                                     and timestamp-recent_decimal[1] <= confirmation_gap)
                        recent_decimal = (signature, timestamp)
                        debug["lcd_decimal"] = {"position": dot, "confirmed": bool(confirmed), "raw": selected["raw_ocr"]}
                        if confirmed:
                            sign = selected["display_value"][:-len(digits)]
                            raw = selected["raw_ocr"]
                            selected.update(parse_reading(sign+digits[:dot]+"."+digits[dot:], selected["unit"]))
                            selected["raw_ocr"] = raw
                            variant = "lcd_decimal_current_pixels"
                        else:
                            if not incomplete_digits and iou(anchor_box, selected["number_bbox"]) >= .6:
                                roi_ocr.remember_display_line(selected, local, timestamp, roi, scale, track_id)
                            debug["rejected_ambiguous_integer"] = selected
                            selected = None
                    elif (track_id, len(digits)) in fractional_tracks:
                        debug["rejected_ambiguous_integer"] = selected
                        selected = None
                if (compact_display and selected and "." not in selected["corrected_ocr"]
                        and len(selected["display_value"].lstrip("+-")) >= ocfg.get("integer_proposal_min_digits", 4) and selected["value"] != 0):
                    original = selected
                    selected = None
                    if args.device == "cpu" and ocfg.get("compact_decimal_retry", False):
                        polygon = next((item.get("polygon") for item in local
                                        if item["bbox"] == original["number_bbox"]), None)
                        before = roi_ocr.recognition_calls
                        recovered = roi_ocr.recover_spaced_decimal(frame, roi, scale, original, polygon)
                        if recovered is not None:
                            selected = recovered
                        roi_calls += roi_ocr.recognition_calls - before
                    if selected is None:
                        debug["rejected_ambiguous_integer"] = original
                    elif selected is not original:
                        debug["decimal_retry"] = {"original": original, "recovered": selected}
                        variant = "gap_contrast"
                if display_recovery and not compact_display and incomplete_digits and selected:
                    debug["rejected_incomplete_digits"] = selected
                    selected = None
                if selected:
                    def to_global(box):
                        return [box[0]/scale+x1, box[1]/scale+y1, box[2]/scale+x1, box[3]/scale+y1]
                    consistent = locator.track_reading({**selected, "bbox": to_global(selected["bbox"]),
                                                       "number_bbox": to_global(selected["number_bbox"])}, timestamp)
                    if not consistent:
                        selected = None
                    elif display_recovery:
                        unstable_marker = unstable_marker or color_display_unstable(frame, to_global(selected["number_bbox"]))
                        if selected["display_decimal_places"]:
                            fractional_tracks.add((track_id, sum(ch.isdigit() for ch in selected["display_value"])))
                            has_numeric_geometry = any(region["numeric"] for region in roi_ocr.regions)
                            if variant in ("full_frame_current_pixels", "display_line_current_pixels") or (
                                    variant == "lcd_decimal_current_pixels" and not has_numeric_geometry):
                                roi_ocr.remember_display_line(selected, local, timestamp, roi, scale, track_id)
                if selected and range_unit and selected["unit"] and selected["unit"] != range_unit:
                    debug["range_unit_conflict"] = {"observed": selected["unit"], "confirmed": range_unit}
                    raw = selected["raw_ocr"]
                    selected = {**selected, **parse_reading(selected["display_value"], range_unit), "raw_ocr": raw}
                    unit_source = "confirmed_fixed_range"
                elif selected and selected["unit"]:
                    last_unit, unit_at = selected["unit"], timestamp
                    unit_source = selected.get("unit_recognition_source", "ocr")
                    if not unstable_marker:
                        range_units.observe(selected["unit"], timestamp)
                elif selected and range_unit:
                    raw = selected["raw_ocr"]
                    selected = {**selected, **parse_reading(selected["display_value"], range_unit), "raw_ocr": raw}
                    unit_source = "confirmed_fixed_range"
                elif selected and last_unit and timestamp - unit_at <= ocfg["unit_memory_seconds"]:
                    raw = selected["raw_ocr"]
                    selected = {**selected, **parse_reading(selected["display_value"], last_unit), "raw_ocr": raw}
                    unit_source = "recent_same_roi"
                else:
                    unit_source = "unknown"
            else:
                unit_source = "unknown"
            row = dict(timestamp=round(timestamp, 6), roi=roi, track_id=track_id,
                       raw_ocr="", corrected_ocr="", value=None, unit=None,
                       display_value=None, display_decimal_places=None,
                       value_g=None, resolution_g=None, confidence=0.0,
                       unit_source=unit_source, ocr_variant=variant,
                       reading_issue=("experimental_sparse_interval" if not read_local else
                                      "display_unit_absent" if (native_lcd or black_lcd) and screen_sample.unit_state == "absent" else
                                      "display_unstable_marker" if unstable_marker else
                                      "numeric_digit_count_unresolved" if "rejected_incomplete_digits" in debug else
                                      "decimal_unresolved" if "rejected_ambiguous_integer" in debug else
                                      "numeric_crop_incomplete" if selected is None and
                                      any(item.get("numeric_crop_incomplete") for item in local) else None))
            if selected:
                for key in ("raw_ocr", "corrected_ocr", "value", "unit", "display_value",
                            "display_decimal_places", "value_g", "resolution_g", "confidence"):
                    row[key] = selected[key]
            if (track_gray_digits and native_lcd and screen_sample.unit_state == "absent"
                    and screen_sample.reading):
                row["unitless_display_value"] = screen_sample.reading["display_value"]
            detector.observe(row)
            if (row["value_g"] is not None and "." in row["corrected_ocr"]
                    and (not display_recovery or unit_source not in ("recent_same_roi", "confirmed_fixed_range"))):
                last_reading_at = timestamp
            if roi is not None and not routed_screen:
                if compact_proposal(locator.active["candidate"], ocfg):
                    proposal_attempts[track_id] = proposal_attempts.get(track_id, 0) + 1
            rows.append(row)
            debug.update(roi=roi, track_id=track_id, roi_ocr=local, reading=row)
            if crop is not None:
                debug.update(preprocessing_mode=mode, roi_scale=scale, compact_display=compact_display)
            debug["global_scan_interval_seconds"] = global_interval
            if screen_tracker is not None:
                if roi is not None and not routed_screen and roi_ocr.region_track == track_id and roi_ocr.detected_at == timestamp:
                    screen_tracker.remember(frame, roi_ocr.regions, track_id)
                debug["experimental_geometry_shift"] = shift
            write_started = time.perf_counter()
            raw_file.write(json_dumps(debug, ensure_ascii=False, allow_nan=False) + "\n")
            writer.writerow({**row, "roi": json_dumps(roi)})
            if timestamp - last_timeline_flush >= 1.3:
                timeline.flush()
                raw_file.flush()
                last_timeline_flush = timestamp
            if timestamp - last_image >= config["debug"]["image_interval_seconds"]:
                annotated = frame.copy()
                for item in debug.get("global_ocr", []):
                    polygon = np.asarray(item["polygon"], dtype="int32")
                    cv2.polylines(annotated, [polygon], True, (0, 255, 0), 1)
                if crop is not None:
                    cv2.rectangle(annotated, (roi[0], roi[1]), (roi[2], roi[3]), (0, 0, 255), 2)
                    write_image(out / "detected_rois" / f"{timestamp:09.3f}.jpg", crop)
                write_image(out / "debug" / f"{timestamp:09.3f}.jpg", annotated)
                last_image = timestamp
            write_seconds += time.perf_counter() - write_started
            now = time.perf_counter()
            if now - last_progress >= 5:
                percent = min(100, timestamp / duration * 100) if duration > 0 else 0
                progress(f"[3/5 OCR] {percent:.1f}% | 视频 {timestamp:.1f}/{duration:.1f} 秒 | "
                         f"已耗时 {now - visual_started:.0f} 秒 | 采样 {len(rows)} 帧 | "
                         f"稳定区间 {len(detector.segments)} | 示值 {row['display_value']} {row['unit']}")
                last_progress = now
    visual_seconds = time.perf_counter() - visual_started
    affinity.close()
    progress(f"[3/5] 画面处理完成，耗时 {visual_seconds:.1f} 秒，接下来处理语音。")
    if audio is not None:
        progress(f"[4/5] 复用实验预读的语音原文，共 {len(segments)} 段。")
    elif not args.skip_asr and meta["has_audio"]:
        from src.asr import transcribe_isolated
        progress("[4/5] 提取音频……")
        asr_started = time.perf_counter()
        audio = extract_audio(args.video, out / "debug/audio.wav", args.max_seconds)
        progress("[4/5] 开始语音识别；加载模型和分析音频时可能暂时没有分段输出。")
        segments, asr_info = transcribe_isolated(audio, effective_config_path, args.device, ROOT, out / "debug/asr_worker.json")
        asr_seconds = time.perf_counter() - asr_started
        progress(f"[4/5] 语音识别完成，共 {len(segments)} 段，耗时 {asr_seconds:.1f} 秒。")
    else:
        progress(f"[4/5] 跳过语音识别：{'指定了 --skip-asr' if args.skip_asr else '视频没有音轨'}。")
    progress("[5/5] 匹配称量事件、解析日期时间并保存结果……")
    events = parse_events(segments, config["asr"]["merge_gap_seconds"], config["asr"]["min_event_seconds"])
    measurements = match_events(events, detector.segments, config["matching"], rows, config["stability"])
    retry_indices = audio_retry_indices(events, measurements, config["matching"])
    if retry_indices and args.device == "cpu":
        from subprocess import CalledProcessError
        retry_started = time.perf_counter()
        windows_path = out / "debug/asr_retry_windows.json"
        windows = [[max(0, events[i]["timestamp"] - 2.5), events[i]["end_timestamp"] + 2.5]
                   for i in retry_indices]
        write_json(windows_path, windows)
        progress(f"[ASR] 对 {len(windows)} 个与视觉量级冲突的短语音片段独立复读。")
        try:
            clips, _ = transcribe_isolated(audio, effective_config_path, args.device, ROOT,
                                           out / "debug/asr_retry.json", windows_path=windows_path)
        except (CalledProcessError, OSError, ValueError) as exc:
            progress(f"[ASR] 短语音复读失败，保留原结果：{exc}")
        else:
            alternatives = {}
            for i, clip in zip(retry_indices, clips):
                decoded = parse_events(clip, config["asr"]["merge_gap_seconds"], config["asr"]["min_event_seconds"])
                if len(decoded) == 1:
                    alternatives[i] = decoded[0]
            events, measurements = accept_audio_retries(events, measurements, alternatives,
                                                       detector.segments, config["matching"], rows,
                                                       config["stability"])
        asr_seconds += time.perf_counter() - retry_started
    if retry_indices:
        flag_unresolved_audio_conflicts(events, measurements, detector.segments, config["matching"])
    from src.visual_candidates import confirm_silent_tail, silent_weighings, visual_candidates, unconfirmed_tail
    matched_bounds = {(m["stable_start"], m["stable_end"]) for m in measurements if m["status"] == "matched"}
    matched_timestamps = ({s["display_reading_timestamp"] for s in detector.segments
                           if (s["start"], s["end"]) in matched_bounds}
                          if dense_windows else None)
    candidates = visual_candidates(detector.segments, max(config["stability"]["stable_seconds"], 3.0),
                                   readings=rows, matched_timestamps=matched_timestamps,
                                   use_unstable_transitions=not events,
                                   max_sample_gap=config["stability"]["max_gap_seconds"])
    write_json(out / "visual_candidates.json", candidates)
    visual_weighings = silent_weighings(candidates, rows) if not events else []
    sample_gap = config["stability"]["max_gap_seconds"]
    tail = unconfirmed_tail(rows, max_gap=sample_gap if not events else None)
    if not meta["has_audio"] and args.max_seconds is None:
        short = confirm_silent_tail(tail, candidates, rows, meta["duration"], sample_gap,
                                    config["stability"].get("silent_eof_min_seconds", 0))
        if short is not None:
            visual_weighings.append({**short, "round_id": len(visual_weighings)+1})
            tail = None
    if not events:
        progress(f"视觉候选 {len(candidates)} 个；无语音称量事件，保留候选供核对，不推定标准重量或次数。")
    time_origin = resolve_time_origin(meta, segments, config.get("time", {}))
    annotate_times(time_origin, measurements, events, detector.segments, rows)
    write_json(out / "time_origin.json", time_origin)
    # ASR runs after vision; fill absolute dates once its opening evidence is available.
    with (out / "timeline.csv").open("w", encoding="utf-8-sig", newline="") as timeline:
        writer = csv.DictWriter(timeline, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({**row, "roi": json_dumps(row["roi"])})
    warnings = list(time_origin["warnings"])
    if events and len(events) != len(candidates):
        warnings.append("speech_visual_evidence_count_mismatch")
    if events and not any(row["status"] == "matched" for row in measurements):
        warnings.append("no_confirmed_measurements")
    if not events:
        warnings.append("visual_candidates_require_review")
    if any(c["separation_evidence"] == "independence_not_proven" for c in candidates):
        warnings.append("visual_candidate_independence_not_proven")
    if any(e["timestamp_source"] == "asr_word_after_gap" for e in events):
        warnings.append("asr_word_alignment_gap_timestamp_approximate")
    identity = ids.result()
    vision_identity = identity.copy()
    identity_sources = {k: "vision_ocr" if v else None for k, v in identity.items()}
    speech_ids = CardIdentityRecognizer(config["identity"]["patterns"], min_votes=1)
    for segment in segments:
        # Preserve the ASR spelling; do not silently change GY into JY.
        speech_ids.observe([{"text": segment["text"], "confidence": math.exp(segment["avg_logprob"])}], segment["start"])
    if config["identity"]["allow_asr_fallback"]:
        for kind, value in speech_ids.result().items():
            if kind != "balance_id" and identity[kind] is None and value is not None:
                identity[kind] = value
                identity_sources[kind] = "asr_unverified"
                warnings.append(f"{kind}_asr_unverified")
    write_json(out / "speech_identity_candidates.json", speech_ids.evidence)
    for kind, value in identity.items():
        if value is None:
            warnings.append(f"{kind}_not_found")
    if args.skip_asr:
        warnings.append("asr_skipped")
    elif not meta["has_audio"]:
        warnings.append("no_audio_stream")
    elif not events:
        warnings.append("no_measurement_speech_events")
    if not detector.segments:
        warnings.append("no_stable_readings")
    if tail and tail.get("measured_value") is not None:
        warnings.append("last_reading_not_stably_confirmed")
    for filename, data in (("asr_segments.json", segments), ("events.json", events),
                           ("stable_segments.json", detector.segments), ("identity_candidates.json", ids.evidence)):
        write_json(out / filename, data)
    metrics = {"device": args.device, "ocr_performance_cpu_count": performance_cpu_count,
               "video": str(args.video.resolve()), "video_metadata": meta,
               "max_seconds": args.max_seconds, "sampled_frames": len(rows),
               "global_ocr_calls": global_calls, "roi_ocr_calls": roi_calls, "total_ocr_calls": ocr.calls + roi_ocr.calls,
               "text_detection_calls": ocr.detection_calls + roi_ocr.detection_calls,
               "roi_recognition_only_calls": roi_ocr.recognition_calls,
               "parsed_readings": sum(r["value"] is not None for r in rows),
               "screen_profile_samples": profile_counts,
               "unit_absent_ocr_skips": unit_absent_skips,
               "readings_with_unit": sum(r["value_g"] is not None for r in rows),
               "stable_segments": len(detector.segments), "speech_events": len(events),
               "matched_events": sum(r["status"] == "matched" for r in measurements),
               "visual_candidate_count": len(candidates),
               "visual_seconds": visual_seconds, "asr_seconds": asr_seconds,
               "model_load_seconds": model_seconds, **timings,
               "global_ocr_seconds": ocr.seconds,
               "roi_ocr_seconds": roi_ocr.seconds - gray_seconds,
               "gray_ocr_seconds": gray_seconds, "gray_ocr_calls": gray_calls,
               "visual_write_seconds": write_seconds,
               "wall_seconds": time.perf_counter() - wall_started,
               "total_seconds": time.perf_counter() - started}
    write_json(out / "result.json", {**identity, "measurements": measurements,
                                  "visual_candidates": candidates,
                                  "visual_weighings": visual_weighings,
                                  "recognition_mode": "speech_events" if events else "visual_candidates",
                                  "unconfirmed_tail": tail,
                                  "warnings": warnings, "metrics": metrics, "asr_info": asr_info,
                                  "time_origin": time_origin,
                                  "identity_sources": identity_sources, "vision_identity": vision_identity,
                                  "operator_identity_status": identity_status,
                                  "video_operator_no": video_operator_no,
                                  "confidence_definition": "OCR score, not calibrated accuracy"})
    write_json(out / "metrics.json", metrics)
    print(json_dumps(metrics, ensure_ascii=False, indent=2), flush=True)
    outcome = f"提取 {len(candidates)} 个视觉稳定候选（需核对）"
    if events:
        outcome += f"；关联 {metrics['matched_events']}/{metrics['speech_events']} 个语音事件"
    completion = "处理完成，未取得正式读数" if "no_confirmed_measurements" in warnings else "识别完成"
    progress(f"{completion}：{outcome}；"
             f"处理耗时 {metrics['total_seconds']:.1f} 秒。结果目录：{out}")


if __name__ == "__main__":
    run(arguments())
