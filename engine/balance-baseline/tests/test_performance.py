"""Fast-path safety contracts without loading OCR models."""
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import cv2  # Keep native module registered while patch.dict restores the module cache.

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class Engine:
    def __init__(self, **kwargs):
        self.paddlex_pipeline = SimpleNamespace(text_rec_model=self.recognize)
        self.detects = 0
        self.fail = False
        self.unitless = False

    def predict(self, image):
        self.detects += 1
        return [{"rec_texts": [f"{image[0, 0, 0]}.0000 g"], "rec_scores": [.9],
                 "rec_polys": [[[2, 2], [14, 2], [14, 8], [2, 8]]]}]

    def recognize(self, crops):
        return [{"rec_text": "invalid" if self.fail else f"{crop[0, 0, 0]}.0000" + ("" if self.unitless else " g"), "rec_score": .9}
                for crop in crops]


def make_ocr():
    spec = importlib.util.spec_from_file_location("src.ocr_contract", ROOT / "src/ocr.py")
    module = importlib.util.module_from_spec(spec)
    cropper = lambda **kwargs: lambda image, polygons: [image.copy() for _ in polygons]
    with patch.dict(sys.modules, {"paddleocr": SimpleNamespace(PaddleOCR=Engine),
                                 "paddlex.inference.pipelines.components": SimpleNamespace(CropByPolys=cropper)}):
        spec.loader.exec_module(module)
    cfg = dict(detection_model="det", recognition_model="rec", cpu_threads=4, enable_mkldnn=True,
               roi_detection_interval_seconds=1, min_confidence=.5, unit_min_confidence=.3)
    return module.OCR(cfg, "cpu")


def test_fresh_pixels_and_detection_recovery():
    ocr = make_ocr()
    roi = [10, 20, 30, 40]
    first = np.full((40, 40, 3), 1, dtype=np.uint8)
    second = np.full((40, 40, 3), 2, dtype=np.uint8)
    assert ocr.read_tracked(first, 0, roi, 2, 1)[0]["text"] == "1.0000 g"
    # Geometry can be reused, but a changed digit must be recognized immediately.
    assert ocr.read_tracked(second, 1/3, roi, 2, 1)[0]["text"] == "2.0000 g"
    assert ocr.engine.detects == 1 and ocr.recognition_calls == 1
    ocr.engine.fail = True
    assert ocr.read_tracked(second, 2/3, roi, 2, 1)[0]["text"] == "2.0000 g"
    assert ocr.engine.detects == 2
    ocr.engine.fail = False
    ocr.read_tracked(first, 1, roi, 2, 2)
    assert ocr.engine.detects == 3  # A different ROI cannot inherit the boxes.
    ocr.read_tracked(first, 2, roi, 2, 2)
    assert ocr.engine.detects == 4  # Periodic detection still runs.
    ocr.read_tracked(first, 2.1, [100, 100, 120, 120], 2, 2)
    assert ocr.engine.detects == 5  # Out-of-crop geometry is invalidated.
    ocr.config["roi_detection_interval_seconds"] = 0
    ocr.read_tracked(first, 2.2, roi, 2, 2)
    assert ocr.engine.detects == 6
    ocr.config["roi_detection_interval_seconds"] = 1
    ocr.read_tracked(first, 2.3, roi, 2, 2, force_detection=True)
    assert ocr.engine.detects == 7


def test_sampling_time_excludes_consumer_work():
    from src.video import sample_frames
    import cv2
    cap = SimpleNamespace(isOpened=lambda: True, get=lambda prop: 30 if prop == cv2.CAP_PROP_FPS else 0,
                          grab=None, retrieve=lambda: (True, np.zeros((2, 2, 3))), release=lambda: None)
    cap.grab = iter([True, False]).__next__
    times = iter([0, 1, 101, 102])
    timings = {}
    with patch("src.video.cv2.VideoCapture", return_value=cap), patch("src.video.time.perf_counter", side_effect=times):
        frames = sample_frames("test.mp4", 3, timings=timings)
        next(frames)
        assert list(frames) == []
    assert timings["decode_seconds"] == 2  # 100 seconds spent by the consumer are excluded.


def test_unit_memory_does_not_invent_recognized_unit():
    ocr = make_ocr()
    frame = np.full((40, 40, 3), 1, dtype=np.uint8)
    roi = [10, 20, 30, 40]
    ocr.read_tracked(frame, 0, roi, 2, 1)
    ocr.engine.unitless = True
    result = ocr.read_tracked(frame, 1/3, roi, 2, 1, allow_unitless=True)
    assert result[0]["text"] == "1.0000" and ocr.engine.detects == 1
    # Unknown units stay unknown; periodic detection and the gray retry resolve them.
    result = ocr.read_tracked(frame, 2/3, roi, 2, 1, allow_unitless=False)
    assert result[0]["text"] == "1.0000" and ocr.engine.detects == 1
    ocr.read_tracked(frame, 1, roi, 2, 1, allow_unitless=False)
    assert ocr.engine.detects == 2


def test_fast_path_recognizes_units_from_current_pixels():
    ocr = make_ocr()
    polygon = lambda x: [[x, 2], [x+6, 2], [x+6, 8], [x, 8]]
    ocr.engine.predict = lambda image: [{"rec_texts": ["1.0000", "g", "Tare"], "rec_scores": [.9]*3,
                                        "rec_polys": [polygon(2), polygon(18), polygon(28)]}]
    batches = []
    current_unit = ["g"]
    def recognize(crops):
        batches.append(len(crops))
        return [{"rec_text": "1.0000" if i == 0 else current_unit[0], "rec_score": .9}
                for i in range(len(crops))]
    ocr.engine.paddlex_pipeline.text_rec_model = recognize
    frame = np.ones((40, 40, 3), dtype=np.uint8)
    roi = [10, 20, 30, 40]
    ocr.read_tracked(frame, 0, roi, 2, 1)
    assert len(ocr.regions) == 2  # Unrelated labels cannot invalidate useful cached geometry.
    assert ocr.read_tracked(frame, 1/3, roi, 2, 1, allow_unitless=True)[0]["text"] == "1.0000"
    current_unit[0] = "mg"
    result = ocr.read_tracked(frame, 2/3, roi, 2, 1, allow_unitless=False)
    # Current implementation reuses geometry, never an old recognized unit.
    assert result[1]["text"] == "mg" and batches == [2, 2]


def test_global_scan_recovers_on_missing_evidence():
    from main import global_scan_interval
    video = dict(global_fps=1, sample_fps=3, tracked_global_interval_seconds=3)
    ids = dict(balance_id="F002", operator_id="JY001")
    assert global_scan_interval(video, ids, True, 10, 10.3, False) == 3
    assert global_scan_interval(video, {**ids, "operator_id": None}, True, 10, 10.3, False) == 1
    assert global_scan_interval(video, ids, False, 10, 10.3, False) == 1
    assert global_scan_interval(video, ids, True, 10, 11, False) == 1
    assert global_scan_interval(video, ids, True, 10, 10.3, True) == 1
    assert global_scan_interval({**video, "tracked_global_interval_seconds": 0}, ids, True, 10, 10.3, False) == 1


def test_gray_retry_keeps_missing_decimal_and_expired_unit_checks():
    from main import needs_gray_retry
    cfg = dict(roi_detection_interval_seconds=1, unit_memory_seconds=2)
    row = dict(corrected_ocr="20.0001", unit=None)
    assert not needs_gray_retry(row, "g", 10, 12, cfg)
    assert needs_gray_retry(row, "g", 10, 12.01, cfg)
    assert needs_gray_retry(row, None, 10, 11, cfg)
    assert needs_gray_retry({**row, "corrected_ocr": "200001"}, "g", 10, 11, cfg)
    assert needs_gray_retry(None, "g", 10, 11, cfg)
    assert needs_gray_retry(row, "g", 10, 11, {**cfg, "roi_detection_interval_seconds": 0})


if __name__ == "__main__":
    test_fresh_pixels_and_detection_recovery()
    test_sampling_time_excludes_consumer_work()
    test_unit_memory_does_not_invent_recognized_unit()
    test_fast_path_recognizes_units_from_current_pixels()
    test_global_scan_recovers_on_missing_evidence()
    test_gray_retry_keeps_missing_decimal_and_expired_unit_checks()
    print("Performance safety checks passed")
