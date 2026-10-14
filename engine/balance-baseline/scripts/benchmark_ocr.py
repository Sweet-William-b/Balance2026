"""Compare CPU settings on the same real full frames and automatically found ROIs."""
import argparse
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import main  # Apply the same local model/cache configuration as the CLI.


class TimedModel:
    def __init__(self, model):
        self.model = model
        self.seconds = 0.0

    def __call__(self, *args, **kwargs):
        started = time.perf_counter()
        results = list(self.model(*args, **kwargs))
        self.seconds += time.perf_counter() - started
        return iter(results)

    def __getattr__(self, name):
        return getattr(self.model, name)


def profile_models(ocr):
    # Diagnostic for the pinned PaddleX 3.3 pipeline, without modifying installed files.
    pipeline = ocr.engine.paddlex_pipeline._pipeline
    pipeline.text_det_model = TimedModel(pipeline.text_det_model)
    pipeline.text_rec_model = TimedModel(pipeline.text_rec_model)
    return pipeline.text_det_model, pipeline.text_rec_model


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True, help="Existing debug/raw_ocr.jsonl")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=12)
    parser.add_argument("--threads", type=int, nargs="+", default=[1, 2, 4, 8])
    parser.add_argument("--cache-capacity", type=int, default=10)
    parser.add_argument("--no-mkldnn", action="store_true")
    parser.add_argument("--det-max-side", type=int)
    parser.add_argument("--roi-model")
    parser.add_argument("--roi-min-width", type=int)
    args = parser.parse_args()
    main.prepare_device("cpu")
    import cv2
    import yaml
    from src.ocr import OCR
    from src.video import sample_frames
    config = yaml.safe_load((ROOT / "config/default.yaml").read_text(encoding="utf-8"))["ocr"]
    records = [json.loads(line) for line in args.reference.open(encoding="utf-8")]
    records = [r for r in records if r.get("roi")]
    if not records or args.samples < 1:
        parser.error("Require positive samples and reference ROIs")
    selected = {round(records[round(i * (len(records)-1) / max(args.samples-1, 1))]["timestamp"], 6):
                records[round(i * (len(records)-1) / max(args.samples-1, 1))]
                for i in range(args.samples)}
    frames = []
    for timestamp, frame in sample_frames(args.video, 3.0):
        record = selected.get(round(timestamp, 6))
        if record:
            x1, y1, x2, y2 = record["roi"]
            crop = cv2.resize(frame[y1:y2, x1:x2], None, fx=config["roi_scale"],
                              fy=config["roi_scale"], interpolation=cv2.INTER_CUBIC)
            frames.append((timestamp, frame, crop))
    results = []
    for threads in args.threads:
        cfg = {**config, "cpu_threads": threads, "enable_mkldnn": not args.no_mkldnn,
               "mkldnn_cache_capacity": args.cache_capacity, "detection_max_side": args.det_max_side}
        started = time.perf_counter()
        global_ocr = OCR(cfg, "cpu")
        roi_ocr = OCR({**cfg, "recognition_model": args.roi_model or cfg["roi_recognition_model"],
                       "recognition_min_width": args.roi_min_width}, "cpu")
        load_seconds = time.perf_counter() - started
        global_det, global_rec = profile_models(global_ocr)
        roi_det, roi_rec = profile_models(roi_ocr)
        output = []
        for timestamp, frame, crop in frames:
            full = global_ocr.read(frame)
            color = roi_ocr.read(crop)
            gray = roi_ocr.read(cv2.cvtColor(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR))
            output.append(dict(timestamp=timestamp, global_ocr=full, color_ocr=color, gray_ocr=gray))
            print(f"CPU threads={threads} mkldnn={cfg['enable_mkldnn']} cache={args.cache_capacity} "
                  f"{len(output)}/{len(frames)} | OCR {global_ocr.seconds + roi_ocr.seconds:.2f}s", flush=True)
        result = dict(threads=threads, mkldnn=cfg["enable_mkldnn"], cache_capacity=args.cache_capacity,
                      samples=len(frames), model_load_seconds=load_seconds,
                      detection_max_side=args.det_max_side,
                      roi_model=args.roi_model or cfg["roi_recognition_model"],
                      roi_min_width=args.roi_min_width,
                      global_seconds=global_ocr.seconds, roi_seconds=roi_ocr.seconds,
                      global_detection_seconds=global_det.seconds, global_recognition_seconds=global_rec.seconds,
                      roi_detection_seconds=roi_det.seconds, roi_recognition_seconds=roi_rec.seconds, outputs=output)
        results.append(result)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        main.write_json(args.output, results)
        print(json.dumps({k:v for k,v in result.items() if k != "outputs"}), flush=True)
        global_ocr.engine.close()
        roi_ocr.engine.close()


if __name__ == "__main__":
    run()
