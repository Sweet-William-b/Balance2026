import numpy as np
import time
from paddleocr import PaddleOCR
from paddlex.inference.pipelines.components import CropByPolys
from .reading_parser import candidates, parse_reading
from .digit_geometry import complete_numeric_polygon, decimal_retry_crops


class OCR:
    def __init__(self, config, device):
        self.engine = PaddleOCR(
            device="gpu:0" if device == "cuda" else "cpu",
            text_detection_model_name=config["detection_model"],
            text_recognition_model_name=config["recognition_model"],
            use_doc_orientation_classify=False, use_doc_unwarping=False,
            use_textline_orientation=False, cpu_threads=config["cpu_threads"],
            enable_mkldnn=config["enable_mkldnn"],
            mkldnn_cache_capacity=config.get("mkldnn_cache_capacity", 10),
            text_det_limit_side_len=config.get("detection_max_side"),
            text_det_limit_type="max" if config.get("detection_max_side") else None,
        )
        self.calls = 0
        self.seconds = 0.0
        self.config = config
        self.recognition_calls = 0
        self.detection_calls = 0
        self.regions = []
        self.region_track = None
        self.detected_at = -float("inf")
        self.unit_detected_at = -float("inf")
        self.crop_regions = CropByPolys(det_box_type="quad")
        if config.get("recognition_min_width"):
            # Keep height/aspect ratio and all pixels; reduce only the minimum blank padding.
            resize = self.engine.paddlex_pipeline.text_rec_model.pre_tfs["ReisizeNorm"]
            resize.rec_image_shape = [*resize.rec_image_shape[:2], config["recognition_min_width"]]

    def read(self, image):
        started = time.perf_counter()
        self.calls += 1
        self.detection_calls += 1
        result = list(self.engine.predict(image))[0]
        items = []
        for text, score, polygon in zip(result["rec_texts"], result["rec_scores"], result["rec_polys"]):
            polygon = np.asarray(polygon, dtype=float)
            bbox = [float(polygon[:, 0].min()), float(polygon[:, 1].min()),
                    float(polygon[:, 0].max()), float(polygon[:, 1].max())]
            items.append({"text": text, "confidence": float(score), "bbox": bbox,
                          "polygon": polygon.tolist()})
        items = self.repair_numeric_regions(image, items)
        self.seconds += time.perf_counter() - started
        return items

    def repair_numeric_regions(self, image, items):
        for item in items:
            reading = parse_reading(item["text"])
            if reading is None or item["confidence"] < self.config["min_confidence"]:
                continue
            repair = complete_numeric_polygon(image, item["polygon"], self.config)
            if repair is None:
                continue
            polygon = np.asarray(repair["polygon"], dtype=float)
            result = list(self.engine.paddlex_pipeline.text_rec_model(
                self.crop_regions(image, [polygon])))[0]
            self.calls += 1
            self.recognition_calls += 1
            minimum_digits = sum(c.isdigit() for c in reading["display_value"]) + repair["extra_digit_count"]
            revised = parse_reading(result["rec_text"])
            item.update(original_ocr_text=item["text"], original_polygon=item["polygon"],
                        polygon=polygon.tolist(),
                        bbox=[float(polygon[:, 0].min()), float(polygon[:, 1].min()),
                              float(polygon[:, 0].max()), float(polygon[:, 1].max())],
                        numeric_edge_evidence=repair, minimum_digits=minimum_digits,
                        confidence=float(result["rec_score"]),
                        recognition_source="expanded_current_pixels")
            if (revised is not None and item["confidence"] >= self.config["min_confidence"]
                    and sum(c.isdigit() for c in revised["display_value"]) >= minimum_digits):
                item["text"] = result["rec_text"]
            else:
                item.update(text="", numeric_crop_incomplete=True,
                            expanded_ocr_text=result["rec_text"])
        return items

    def recover_spaced_decimal(self, frame, roi, scale, reading, polygon):
        """Re-read faint ink between digit bodies and the adjacent unit on this frame."""
        import cv2
        digits = reading["display_value"].lstrip("+-")
        crops = decimal_retry_crops(frame, roi, scale, reading["number_bbox"], polygon, len(digits))
        if crops is None:
            return None
        enhanced, thickened, joint, scores = crops
        started = time.perf_counter()
        first, second, context = self.engine.paddlex_pipeline.text_rec_model([
            cv2.cvtColor(enhanced, cv2.COLOR_GRAY2BGR), cv2.cvtColor(thickened, cv2.COLOR_GRAY2BGR), joint])
        self.calls += 1
        self.recognition_calls += 1
        self.seconds += time.perf_counter() - started
        confirmed = []
        for answer in (first, second):
            parsed = parse_reading(answer["rec_text"])
            if not parsed or parsed["unit"] or answer["rec_score"] < self.config["min_confidence"]:
                continue
            value = parsed["display_value"]
            if (value.replace(".", "") != reading["display_value"]
                    or value.lstrip("+-").find(".") != scores.index(max(scores)) + 1):
                return None
            confirmed.append(answer)
        if not confirmed:
            return None
        number = max(confirmed, key=lambda answer: answer["rec_score"])
        joint_reading = parse_reading(context["rec_text"])
        unit = reading.get("unit")
        if (joint_reading and joint_reading["unit"] and context["rec_score"] >= self.config["min_confidence"]
                and joint_reading["display_value"].replace(".", "") == reading["display_value"]):
            if unit and unit != joint_reading["unit"]:
                return None
            unit = joint_reading["unit"]
        return {**reading, **parse_reading(number["rec_text"], unit),
                "confidence": float(min(number["rec_score"], reading["confidence"])),
                "unit_recognition_source": "current_frame_decimal_retry",
                "numeric_retry_texts": [first["rec_text"], second["rec_text"]],
                "context_ocr": context["rec_text"], "context_confidence": float(context["rec_score"]),
                "decimal_blob_scores": scores}

    def read_unit_regions(self, image, items, timestamp, roi, scale, track_id, geometry_shift=None):
        # Carry only geometry. Recognize the unit again from this frame, without
        # extending the existing deadline for carrying a previously read unit.
        if (track_id != self.region_track or
                timestamp-self.unit_detected_at > self.config.get("unit_geometry_seconds", 10.0)
                or any(item["text"].strip().lower() in ("g", "mg", "m") for item in items)):
            return items
        offset = np.asarray(roi[:2], dtype=float)
        if geometry_shift is not None:
            offset -= geometry_shift
        polygons = [(np.asarray(r["polygon"])-offset)*scale for r in self.regions if not r["numeric"]]
        h, w = image.shape[:2]
        polygons = [p for p in polygons if (p[:, 0] >= 0).all() and (p[:, 0] < w).all()
                    and (p[:, 1] >= 0).all() and (p[:, 1] < h).all()]
        if not polygons:
            return items
        started = time.perf_counter()
        results = list(self.engine.paddlex_pipeline.text_rec_model(self.crop_regions(image, polygons)))
        self.calls += 1
        self.recognition_calls += 1
        for result, p in zip(results, polygons):
            items.append({"text": result["rec_text"], "confidence": float(result["rec_score"]),
                          "polygon": p.tolist(),
                          "bbox": [float(p[:, 0].min()), float(p[:, 1].min()),
                                   float(p[:, 0].max()), float(p[:, 1].max())],
                          "geometry_source": "tracked_unit_detection"})
        self.seconds += time.perf_counter()-started
        return items

    def read_tracked(self, image, timestamp, roi, scale, track_id, force_detection=False,
                     allow_unitless=False, geometry_shift=None):
        """Reuse only text geometry; recognize current pixels at every sample."""
        if force_detection or track_id != self.region_track:
            self.regions = []
            self.unit_detected_at = -float("inf")
        interval = self.config.get("roi_detection_interval_seconds", 0.0)
        if (not force_detection and interval > 0 and self.regions and self.region_track == track_id
                and (timestamp - self.detected_at < interval - 1e-6 or geometry_shift is not None)):
            offset = np.asarray(roi[:2], dtype=float)
            if geometry_shift is not None:
                offset -= geometry_shift
            regions = self.regions
            polygons = [(np.asarray(region["polygon"]) - offset) * scale for region in regions]
            h, w = image.shape[:2]
            inside = bool(polygons) and all((p[:, 0] >= 0).all() and (p[:, 0] < w).all()
                         and (p[:, 1] >= 0).all() and (p[:, 1] < h).all() for p in polygons)
            if inside:
                started = time.perf_counter()
                crops = self.crop_regions(image, polygons)
                # Reuse the already loaded recognition model, not its previous output.
                results = list(self.engine.paddlex_pipeline.text_rec_model(crops))
                self.calls += 1
                self.recognition_calls += 1
                items = []
                for result, polygon in zip(results, polygons):
                    items.append({"text": result["rec_text"], "confidence": float(result["rec_score"]),
                                  "bbox": [float(polygon[:, 0].min()), float(polygon[:, 1].min()),
                                           float(polygon[:, 0].max()), float(polygon[:, 1].max())],
                                  "polygon": polygon.tolist(), "geometry_source": "tracked_detection"})
                self.seconds += time.perf_counter() - started
                found = candidates(items, self.config["min_confidence"], self.config["unit_min_confidence"])
                complete = all(complete_numeric_polygon(image, item["polygon"], self.config) is None
                               and sum(c.isdigit() for c in (parse_reading(item["text"]) or {}).get("display_value", ""))
                               == region.get("digits", 0)
                               for item, region in zip(items, regions) if region["numeric"])
                if complete and any("." in c["corrected_ocr"] for c in found):
                    items = self.read_unit_regions(image, items, timestamp, roi, scale, track_id, geometry_shift)
                    return items
        items = self.read(image)
        items = self.read_unit_regions(image, items, timestamp, roi, scale, track_id)
        self.remember_regions(items, timestamp, roi, scale, track_id)
        return items

    def remember_regions(self, items, timestamp, roi, scale, track_id):
        """Accept freshly detected color/gray geometry, never cached text."""
        old_units = [r for r in self.regions if not r["numeric"]]
        same_track = self.region_track == track_id
        regions = []
        fresh_unit = False
        for item in items:
            reading = parse_reading(item["text"])
            unit = item["text"].strip().lower() in ("g", "mg", "m")
            if not reading and not unit:
                continue
            if item["confidence"] < (self.config["min_confidence"] if reading else self.config["unit_min_confidence"]):
                continue
            regions.append({"polygon": (np.asarray(item["polygon"])/scale+roi[:2]).tolist(),
                            "numeric": reading is not None,
                            "digits": sum(c.isdigit() for c in reading["display_value"]) if reading else 0})
            fresh_unit = fresh_unit or (unit and item.get("geometry_source") != "tracked_unit_detection")
        if not same_track:
            self.unit_detected_at = -float("inf")
        if fresh_unit:
            self.unit_detected_at = timestamp
        if (same_track and not any(not r["numeric"] for r in regions)
                and timestamp-self.unit_detected_at <= self.config.get("unit_geometry_seconds", 10.0)):
            regions.extend(old_units)
        self.regions = regions
        self.region_track = track_id
        self.detected_at = timestamp
