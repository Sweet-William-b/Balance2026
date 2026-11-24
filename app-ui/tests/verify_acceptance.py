"""验收缺陷回归：全部使用临时库，不打开现用数据库。"""
import base64
import json
import sys
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))
sys.path.insert(0, str(APP.parent / "engine" / "balance-baseline"))
from db import connect, bootstrap, DatabaseError
from db.seed_demo import seed_database
from db.migrate import split_statements
from models import verification as vm, evidence
from services import verification as service, measurement_review as review, pdf_archive, record_print, files, security
from services.errors import ValidationError, ConflictError, ForbiddenError
from src.visual_candidates import visual_candidates


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        (APP / ".cache").mkdir(exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(prefix="acceptance-", dir=APP / ".cache")
        self.db = connect(Path(self.tmp.name) / "balance.db")
        bootstrap(self.db)
        seed_database(self.db)
        self.op = self.db.query_one("SELECT * FROM user_account WHERE login_name='operator'")
        self.rv = self.db.query_one("SELECT * FROM user_account WHERE login_name='reviewer'")
        self.balance = self.db.query_one("SELECT * FROM balance ORDER BY serial_no LIMIT 1")
        self.ws = self.db.query_one("SELECT * FROM weight_set ORDER BY set_no LIMIT 1")

    def tearDown(self):
        self.db.close_all()
        self.tmp.cleanup()

    def result(self, confidence=.95):
        return {"balance_id": self.balance["serial_no"], "measurements": [
            {"status": "matched", "standard_value_g": nominal, "display_value": str(nominal) + ".0000",
             "display_unit": "g", "display_decimal_places": 4, "measured_value": nominal,
             "display_reading_timestamp": seq * 10, "confidence": confidence}
            for seq, nominal in enumerate([200]*3 + [50]*3 + [10]*3, 1)]}

    def create(self, result=None):
        return service.create_from_run(self.db, actor=self.op, result=result or self.result(),
            weight_set_id=self.ws["id"], video_start_time="2026-11-10T10:00:00+08:00")

    def conditions(self, rid, note=None):
        return service.set_conditions(self.db, actor=self.op, record_id=rid, cleanliness="ok",
            level_status="ok", inner_calib_result="pass", outer_calib_result="pass", abnormal_note=note)

    def confirm(self, data):
        rid = data["record"]["id"]
        self.conditions(rid)
        service.submit_record(self.db, actor=self.op, record_id=rid)
        return service.confirm_record(self.db, actor=self.rv, record_id=rid)

    def test_over_range_and_legacy_draft(self):
        self.db.execute("UPDATE balance_range SET max_value_g=120 WHERE balance_id=?", (self.balance["id"],))
        with self.assertRaises(ValidationError): self.create()
        self.db.execute("UPDATE balance_range SET max_value_g=220 WHERE balance_id=?", (self.balance["id"],))
        data = self.create(); rid = data["record"]["id"]; self.conditions(rid)
        # 模拟历史错误快照，测试库中移除对应保护，生产代码不执行。
        self.db.execute("DROP TRIGGER trg_config_snapshot_no_update")
        self.db.execute("UPDATE config_snapshot SET max_value_g=120 WHERE verification_id=?", (rid,))
        with self.assertRaises(ConflictError): service.submit_record(self.db, actor=self.op, record_id=rid)

    def test_missing_conditions_and_explanation(self):
        data = self.create(); rid = data["record"]["id"]
        with self.assertRaises(ValidationError): service.submit_record(self.db, actor=self.op, record_id=rid)
        with self.assertRaises(ValidationError):
            service.set_conditions(self.db, actor=self.op, record_id=rid, cleanliness="abnormal", level_status="ok",
                inner_calib_result="pass", outer_calib_result="pass", abnormal_note="无")
        self.db.execute("UPDATE verification SET status='pending_review' WHERE id=?", (rid,))
        with self.assertRaises(ValidationError): service.confirm_record(self.db, actor=self.rv, record_id=rid)
        self.db.execute("UPDATE verification SET status='confirmed' WHERE id=?", (rid,))
        with self.assertRaises(ValidationError): record_print.build_print_payload(self.db, actor=self.rv, record_id=rid)

    def test_external_check_na_prevents_release_even_on_old_records(self):
        rid = self.create()["record"]["id"]
        saved = service.set_conditions(self.db, actor=self.op, record_id=rid, cleanliness="ok",
            level_status="ok", inner_calib_result="na", outer_calib_result="na")
        self.assertEqual(saved["record"]["releaseStatus"], "unusable")
        service.submit_record(self.db, actor=self.op, record_id=rid)
        confirmed = service.confirm_record(self.db, actor=self.rv, record_id=rid)
        self.assertEqual(confirmed["record"]["releaseStatus"], "unusable")
        vm.set_release_status(self.db, rid, "usable")  # Simulate the value saved by an old release.
        self.assertEqual(service.get_record(self.db, rid, actor=self.rv)["record"]["releaseStatus"], "unusable")
        self.assertEqual(service.list_records(self.db, actor=self.rv)["rows"][0]["releaseStatus"], "unusable")

    def test_offline_collection_context_requires_review_time_check(self):
        from services import tasks

        checks = dict.fromkeys(("equipment", "identity_card", "camera_frame"), "2026-11-10T09:59:58+08:00")
        metadata = json.loads(tasks._collection_context(json.dumps({"checks": checks, "timePending": True})))
        data = service.create_from_run(self.db, actor=self.op, result=self.result(), weight_set_id=self.ws["id"],
            video_start_time="2026-11-10T10:00:00+08:00", collection_context=metadata)
        rid = data["record"]["id"]
        self.conditions(rid)
        service.submit_record(self.db, actor=self.op, record_id=rid)
        with self.assertRaisesRegex(ValidationError, "先核对"):
            service.confirm_record(self.db, actor=self.rv, record_id=rid)
        saved = service.confirm_record(self.db, actor=self.rv, record_id=rid, collection_time_checked=True)
        self.assertEqual(saved["record"]["collection"], metadata)
        self.assertEqual(saved["record"]["status"], "confirmed")

    def test_low_confidence_review_and_concurrency(self):
        from api.v1.records_api import _anomalies
        data = self.create(self.result(.1)); rid = data["record"]["id"]; self.conditions(rid)
        self.assertTrue(data["measurements"][0]["needsReview"])
        self.assertIn("low_confidence", _anomalies(data["measurements"][0]))
        with self.assertRaises(ConflictError): service.submit_record(self.db, actor=self.op, record_id=rid)
        fixed = review.edit_measurements(self.db, actor=self.op, record_id=rid, expected_version=1,
            edits=[{"seq": i, **({"measuredAt": "2026-11-10T02:00:10.000Z"} if i == 1 else {})}
                   for i in range(1, 10)], reason="逐项核对录像与屏幕")
        self.assertFalse(any(m["needsReview"] for m in fixed["measurements"]))
        self.assertIn("low_confidence", fixed["measurements"][0]["anomalies"])
        with self.assertRaises(ConflictError): review.edit_measurements(self.db, actor=self.op, record_id=rid,
            expected_version=1, edits=[{"seq": 1}], reason="旧页面请求")
        service.submit_record(self.db, actor=self.op, record_id=rid)

    def test_manual_units_original_and_recalculation(self):
        data = self.create(); rid = data["record"]["id"]
        fixed = review.edit_measurements(self.db, actor=self.op, record_id=rid, expected_version=1,
            edits=[{"seq": 1, "rawDisplayValue": "200000.2000", "rawDisplayUnit": "mg"}], reason="按录像更正单位")
        row = fixed["measurements"][0]
        self.assertEqual(row["normalizedG"], 200.0002)
        self.assertEqual(row["rawDisplayValue"], "200000.2000")
        self.assertEqual(row["original"]["raw_display_value"], "200.0000")
        with self.assertRaises(Exception):
            self.db.execute("UPDATE verification_measurement SET original_json='{}' WHERE verification_id=?", (rid,))
        with self.assertRaises(ForbiddenError): review.edit_measurements(self.db, actor=self.rv, record_id=rid,
            expected_version=2, edits=[{"seq": 1}], reason="越权")
        with self.assertRaises(ValidationError): review.edit_measurements(self.db, actor=self.op, record_id=rid,
            expected_version=2, edits=[{"seq": 1, "rawDisplayValue": "NaN"}], reason="错误示值")

    def test_video_precision_and_retake_evidence(self):
        from services import balances
        balances.update_weight_set(self.db, actor=self.rv, set_id=self.ws["id"],
                                   calibration_due_on="2026-11-09")
        result = self.result()
        result["measurements"][0].update(display_value="200000.1", display_unit="mg",
            measured_value=200.0001, display_raw_ocr="° 200000.1",
            display_unit_source="recent_same_roi", stable_start=7, stable_end=10)
        self.db.execute("UPDATE balance_range SET division_mg=0.01 WHERE balance_id=?", (self.balance["id"],))
        data = self.create(result)
        row, record = data["measurements"][0], data["record"]
        self.assertEqual(record["weightSet"]["calibrationDueOn"], "2026-11-09")
        self.assertEqual(row["rangeObservation"]["displayDivisionMg"], "0.1")
        self.assertTrue(row["rangeObservation"]["mismatch"])
        self.assertEqual(row["videoObservation"]["intervalSeconds"], 3)
        self.assertTrue(row["videoObservation"]["unstableSymbolObserved"])
        self.assertEqual(row["videoObservation"]["unitSource"], "recent_same_roi")
        args = dict(actor=self.op, record_id=record["id"], expected_version=1, reason="实测重新称量")
        with patch.object(review.media, "record_video_duration", return_value=272.399667):
            with self.assertRaisesRegex(ValidationError, "新位置"):
                review.edit_measurements(self.db, **args, edits=[{"seq": 1, "retake": True}])
            for retake in (False, True):
                with self.assertRaisesRegex(ValidationError, "超出原视频时长"):
                    review.edit_measurements(self.db, **args, edits=[{
                        "seq": 1, "retake": retake, "videoOffsetSec": 999,
                        "measuredAt": "2026-11-10T10:16:39+08:00",
                    }])
            fixed = review.edit_measurements(self.db, **args, edits=[{
                "seq": 1, "retake": True, "rawDisplayValue": "200.00001", "rawDisplayUnit": "g",
                "videoOffsetSec": 11, "measuredAt": "2026-11-10T10:00:11+08:00",
            }])
        row, version = fixed["measurements"][0], fixed["record"]["versions"][-1]
        self.assertEqual(row["videoOffsetSec"], 11)
        self.assertFalse(row["rangeObservation"]["mismatch"])
        self.assertNotIn("videoObservation", row)
        self.assertEqual(version["retakeSeqs"], [1])
        self.assertEqual(json.loads(version["before_value"])[0]["video_offset_sec"], 10)

    def test_confirmed_revision_and_controlled_correction(self):
        data = self.confirm(self.create()); rid = data["record"]["id"]; old_version = data["record"]["versionNo"]
        proposal = service.request_correction(self.db, actor=self.op, record_id=rid, reason="录像核对更正",
            changes={"measurements": [{"seq": 1, "rawDisplayValue": "200.0003"}]})
        self.assertEqual(vm.measurements_of(self.db, rid)[0]["raw_display_value"], "200.0000")
        fixed = service.decide_correction(self.db, actor=self.rv, correction_id=proposal["id"], approve=True)
        self.assertEqual(fixed["measurements"][0]["rawDisplayValue"], "200.0003")
        revisions = evidence.revisions(self.db, rid)
        self.assertEqual([r["version_no"] for r in revisions], [old_version, old_version+1])
        self.assertEqual(json.loads(revisions[0]["payload"])["measurements"][0]["rawDisplayValue"], "200.0000")
        with self.assertRaises(Exception): self.db.execute("DELETE FROM record_revision WHERE verification_id=?", (rid,))

    def test_pending_edit_requires_resubmission(self):
        data = self.create(); rid = data["record"]["id"]; self.conditions(rid)
        service.submit_record(self.db, actor=self.op, record_id=rid)
        fixed = review.edit_measurements(self.db, actor=self.op, record_id=rid, expected_version=2,
            edits=[{"seq": 1, "rawDisplayValue": "200.0002"}], reason="提交后核对录像修正")
        self.assertEqual(fixed["record"]["status"], "draft")
        self.assertIsNone(fixed["record"]["reviewer"]["id"])
        with self.assertRaises(ConflictError): service.confirm_record(self.db, actor=self.rv, record_id=rid)
        service.submit_record(self.db, actor=self.op, record_id=rid)
        service.confirm_record(self.db, actor=self.rv, record_id=rid)

    def test_inclusive_limits_after_database_read_and_review(self):
        result = self.result()
        for index, reading in {0: "199.9000", 1: "200.1000", 3: "49.9750", 4: "50.0250"}.items():
            result["measurements"][index].update(display_value=reading, measured_value=float(reading))
        rid = self.create(result)["record"]["id"]
        self.db.close_all()
        self.db = connect(Path(self.tmp.name) / "balance.db")
        self.conditions(rid)
        submitted = service.submit_record(self.db, actor=self.op, record_id=rid)
        fixed = review.edit_measurements(self.db, actor=self.op, record_id=rid,
            expected_version=submitted["record"]["versionNo"],
            edits=[{"seq": index + 1} for index in (0, 1, 3, 4)], reason="逐项核对边界值")
        self.assertTrue(all(m["judgement"] == "pass" for m in fixed["measurements"]))
        service.submit_record(self.db, actor=self.op, record_id=rid)
        service.confirm_record(self.db, actor=self.rv, record_id=rid)
        self.assertEqual(service.judge("199.899999", 199.9, 200.1), "fail")
        self.assertEqual(service.judge("200.100001", 199.9, 200.1), "fail")

    def test_print_immutable_and_complete(self):
        result = self.result(); result["measurements"][3].update(display_value="50000.05", display_unit="mg", measured_value=50.00005)
        data = self.confirm(self.create(result)); rid = data["record"]["id"]
        first = record_print.render_single_day_html(record_print.build_print_payload(self.db, actor=self.rv, record_id=rid))
        self.assertEqual(data["measurements"][3]["normalizedGText"], "50.00005")
        self.assertIn("50000.05 mg", first); self.assertIn("50.00005 g", first)
        weekly = record_print.render_weekly_html(record_print.build_weekly_print_payload(self.db, actor=self.rv, record_id=rid))
        self.assertIn("50.00005 g", weekly)
        self.assertIn("10:00:40", first); self.assertIn("合格", first)
        self.db.execute("UPDATE balance SET device_serial='CHANGED', internal_calibration_method='manual' WHERE id=?", (self.balance["id"],))
        self.db.execute("UPDATE user_account SET display_name='CHANGED' WHERE id=?", (self.op["id"],))
        second = record_print.render_single_day_html(record_print.build_print_payload(self.db, actor=self.rv, record_id=rid))
        self.assertEqual(first, second)

    def test_print_generation_failure_audited_and_retryable(self):
        from unittest.mock import patch
        data = self.confirm(self.create()); rid = data["record"]["id"]
        with patch.object(record_print, "render_single_day_html", side_effect=RuntimeError("synthetic print failure")):
            with self.assertRaises(RuntimeError): record_print.render_for_record(self.db, actor=self.rv, record_id=rid)
        self.assertEqual(vm.find(self.db, rid)["status"], "confirmed")
        self.assertGreater(self.db.scalar("SELECT COUNT(*) FROM audit_log WHERE action='export' AND result='failed'"), 0)
        self.assertIn("200.0000 g", record_print.render_for_record(self.db, actor=self.rv, record_id=rid))

    def test_pdf_archive_backup_restore_and_failure(self):
        from pypdfium2 import PdfDocument

        data = self.confirm(self.create()); rid = data["record"]["id"]; version = data["record"]["versionNo"]
        broken = base64.b64encode(b"%PDF-1.4\nsynthetic archive transport fixture\n%%EOF\n").decode()
        with self.assertRaises(ValidationError):
            pdf_archive.archive(self.db, actor=self.rv, record_id=rid, version=version, data_base64=broken)
        self.assertEqual(evidence.pdfs(self.db, rid), [])
        buffer = BytesIO()
        with PdfDocument.new() as document:
            document.new_page(595, 842).close()
            document.save(buffer)
        raw = buffer.getvalue()
        encoded = base64.b64encode(raw).decode()
        with self.assertRaisesRegex(ValidationError, "PDF 内容"):
            pdf_archive.archive(self.db, actor=self.rv, record_id=rid, version=version, data_base64=encoded)
        self.assertEqual(evidence.pdfs(self.db, rid), [])
        # The matching Chrome-generated PDF case lives in verify_browser.mjs.
        with patch.object(pdf_archive, "_validate_pages"):
            item = pdf_archive.archive(self.db, actor=self.rv, record_id=rid, version=version, data_base64=encoded)
            same = pdf_archive.archive(self.db, actor=self.rv, record_id=rid, version=version, data_base64=encoded)
        self.assertEqual(item["id"], same["id"])
        self.assertEqual(base64.b64decode(pdf_archive.download(self.db, actor=self.op, file_id=item["id"])["dataBase64"]), raw)
        destination = Path(self.tmp.name) / "backup"
        destination.mkdir(); manifest = files.archive_attachments(self.db, destination) if hasattr(files, 'archive_attachments') else files.archive_files(self.db, destination)
        self.assertTrue(manifest)
        self.db.backup_to(destination / "balance.db")
        sys.path.insert(0, str(APP.parent / "tools"))
        from restore_backup import restore_backup
        restored_dir = Path(self.tmp.name) / "restored"
        restore_backup(destination / "balance.db", destination / "files.json", restored_dir)
        restored = connect(restored_dir / "balance.db")
        try:
            self.assertEqual(pdf_archive.download(restored, actor=self.op, file_id=item["id"])["sha256"], item["sha256"])
            self.assertEqual(evidence.pdfs(restored, rid)[0]["version_no"], version)
        finally:
            restored.close_all()
        with self.assertRaises(ValidationError): pdf_archive.archive(self.db, actor=self.rv, record_id=rid, version=version, data_base64="bad")
        self.assertEqual(vm.find(self.db, rid)["status"], "confirmed")
        self.assertGreater(self.db.scalar("SELECT COUNT(*) FROM audit_log WHERE action='export' AND result='failed'"), 0)

    def test_visual_candidates_and_empty_draft(self):
        segments = [dict(start=0, end=5, confirmed_at=3, value_g=0, resolution_g=.0001, unit="g", display_value="0.0000"),
                    dict(start=10, end=15, confirmed_at=13, value_g=200, resolution_g=.0001, unit="g", display_value="200.0000"),
                    dict(start=20, end=22, confirmed_at=21, value_g=50, resolution_g=.0001, unit="g", display_value="50.0000")]
        candidates = visual_candidates(segments)
        self.assertEqual(len(candidates), 1); self.assertIsNone(candidates[0]["standard_value_g"])
        result = {"balance_id": self.balance["serial_no"], "measurements": [], "visual_candidates": candidates}
        data = service.create_from_run(self.db, actor=self.op, result=result, weight_set_id=self.ws["id"],
            video_start_time="2026-11-10T10:00:00+08:00", allow_incomplete=True)
        self.assertEqual(len(data["measurements"]), 1)
        self.assertTrue(data["measurements"][0]["isPrefilled"])
        self.assertTrue(data["measurements"][0]["needsReview"])
        self.assertEqual(vm.measurements_of(self.db, data["record"]["id"]), [])
        self.assertIsNone(data["record"]["overallResult"])
        self.assertEqual(len(data["record"]["snapshot"]["weights"]), 3)
        self.assertEqual(len(data["record"]["visualCandidates"]), 1)
        with self.assertRaises(ConflictError): service.submit_record(self.db, actor=self.op, record_id=data["record"]["id"])

    def test_recognition_evidence_survives_reload_and_mobile_projection(self):
        from api.request import Request
        from api.v1.records_api import get_record

        candidate = {
            "candidate_id": "visual-1", "start": 10, "end": 15,
            "display_value": "2000.050", "display_unit": "mg", "measured_value": 2.00005,
            "display_decimal_places": 3, "display_reading_timestamp": 14,
            "source_segment_index": 0, "source_track_id": 1, "source_roi": [1, 2, 30, 40],
            "separation_evidence": "first_visible_candidate", "standard_value_g": None,
            "needs_review": True,
        }
        tail = {
            "display_value": "2000.070", "display_unit": "mg", "measured_value": 2.00007,
            "timestamp": 43.5, "status": "insufficient_stable_evidence", "needs_review": True,
        }
        result = {
            "balance_id": self.balance["serial_no"], "measurements": [],
            "visual_candidates": [candidate], "recognition_mode": "visual_candidates",
            "warnings": ["last_reading_not_stably_confirmed"], "unconfirmed_tail": tail,
        }
        data = service.create_from_run(self.db, actor=self.op, result=result,
            weight_set_id=self.ws["id"], video_start_time="2026-11-10T10:00:00+08:00",
            allow_incomplete=True)
        rid = data["record"]["id"]
        self.db.close_all()
        self.db = connect(Path(self.tmp.name) / "balance.db")
        reloaded = service.get_record(self.db, rid, actor=self.op)
        self.assertEqual(reloaded["record"]["recognitionEvidence"], {
            "recognition_mode": "visual_candidates", "warnings": result["warnings"],
            "unconfirmed_tail": tail,
        })
        self.assertEqual(reloaded["record"]["visualCandidates"], [candidate])
        self.assertEqual(vm.measurements_of(self.db, rid), [])
        request = Request(db=self.db, method="GET", path=f"/api/v1/records/{rid}",
                          body={"_params": {"id": rid}}, actor=self.op)
        status, mobile = get_record(request)
        self.assertEqual(status, 200)
        self.assertEqual(mobile["recognition_evidence"], reloaded["record"]["recognitionEvidence"])
        self.assertEqual(mobile["visual_candidates"], [candidate])
        self.assertTrue(all(item["normalized_value_g"] is None for item in mobile["measurements"]))
        with self.assertRaises(ConflictError):
            service.submit_record(self.db, actor=self.op, record_id=rid)
        set_context = evidence.set_context

        def save_legacy_context(db, record_id, context, candidates):
            context.pop("recognition")
            set_context(db, record_id, context, candidates)

        with patch.object(evidence, "set_context", side_effect=save_legacy_context):
            legacy = self.create()
        legacy_id = legacy["record"]["id"]
        self.assertEqual(service.get_record(self.db, legacy_id, actor=self.op)["record"]["recognitionEvidence"], {})
        request.body = {"_params": {"id": legacy_id}}
        self.assertEqual(get_record(request)[1]["recognition_evidence"], {})

    def test_partial_and_legacy_compressed_slots_can_be_completed(self):
        result = self.result()
        result["measurements"] = [result["measurements"][i] for i in (0, 3, 4, 6)]
        data = service.create_from_run(self.db, actor=self.op, result=result, weight_set_id=self.ws["id"],
            video_start_time="2026-11-10T10:00:00+08:00", allow_incomplete=True)
        rid = data["record"]["id"]
        self.assertEqual([m["seq"] for m in data["measurements"]], [1, 4, 5, 7])
        rows = vm.measurements_of(self.db, rid)
        self.db.execute("UPDATE verification_measurement SET seq=seq+100 WHERE verification_id=?", (rid,))
        for seq, row in enumerate(rows, 1):
            self.db.execute("UPDATE verification_measurement SET seq=? WHERE id=?", (seq, row["id"]))
        projected = service.get_record(self.db, rid, actor=self.op)
        self.assertEqual([m["seq"] for m in projected["measurements"]], [1, 4, 5, 7])
        edits = [{"seq": seq, "rawDisplayValue": f"{nominal}.0000", "rawDisplayUnit": "g", "videoOffsetSec": seq*10}
                 for seq, nominal in enumerate([200]*3+[50]*3+[10]*3, 1)]
        fixed = review.edit_measurements(self.db, actor=self.op, record_id=rid, expected_version=1,
            edits=edits, reason="逐项核对并补齐旧部分草稿")
        self.assertEqual(len(fixed["measurements"]), 9)
        self.conditions(rid)
        service.submit_record(self.db, actor=self.op, record_id=rid)

    def test_finalize_one_group_task_and_fill_missing_slots(self):
        from api.request import Request
        from api.v1.tasks_api import finalize
        from db import new_id, now_iso
        from models import tasks as task_model

        self.db.execute("UPDATE balance SET default_weight_set_id=? WHERE id=?",
                        (self.ws["id"], self.balance["id"]))
        task_id = new_id()
        task_model.insert(self.db, task_id=task_id, client_request_id=new_id(), user_id=self.op["id"],
            source="web", balance_id=self.balance["id"], weight_set_id=self.ws["id"],
            department="化学室", video_file_id=None, video_start_time="", created_at=now_iso())
        task_model.mark_awaiting_time(self.db, task_id)
        runs = Path(self.tmp.name) / "runs"
        task_folder = runs / f"task_{task_id}"
        task_folder.mkdir(parents=True)
        result = self.result()
        result["measurements"] = result["measurements"][3:6]
        candidates = [{"candidate_id": f"candidate-{i}", "display_value": str(nominal),
                       "display_unit": "g", "display_reading_timestamp": i * 10}
                      for i, nominal in enumerate([200]*3+[50]*3+[10]*3, 1)]
        result["visual_candidates"] = candidates
        (task_folder / "result.json").write_text(json.dumps(result), encoding="utf-8")
        request = Request(db=self.db, method="POST", path=f"/api/v1/tasks/{task_id}/start-time", actor=self.op,
            body={"video_start_time": "2026-11-10T10:00:00+08:00", "_params": {"id": task_id}})
        with patch("services.tasks.RUNS_DIR", runs):
            with patch.object(task_model, "complete_with_time", side_effect=RuntimeError("模拟任务关联失败")):
                with self.assertRaises(RuntimeError):
                    finalize(request)
            self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM verification"), 0)
            status, data = finalize(request)
            with self.assertRaises(ConflictError):
                finalize(request)
        rid = data["record"]["id"]
        self.assertEqual(status, 200)
        self.assertEqual(task_model.find(self.db, task_id)["record_id"], rid)
        self.assertEqual([m["seq"] for m in data["measurements"]], [4, 5, 6])
        self.assertEqual(data["record"]["visualCandidates"], candidates)
        self.assertIsNone(data["record"]["overallResult"])
        self.conditions(rid)
        with self.assertRaises(ConflictError):
            service.submit_record(self.db, actor=self.op, record_id=rid)
        review.edit_measurements(self.db, actor=self.op, record_id=rid, expected_version=1,
            edits=[{"seq": i, "candidateId": c["candidate_id"], "rawDisplayValue": c["display_value"],
                    "rawDisplayUnit": "g", "videoOffsetSec": i * 10}
                   for i, c in enumerate(candidates, 1) if i not in (4, 5, 6)], reason="对照录像补齐缺测项")
        service.submit_record(self.db, actor=self.op, record_id=rid)
        service.confirm_record(self.db, actor=self.rv, record_id=rid)

    def test_role_baseline(self):
        self.assertTrue(security.has_permission("reviewer", "balance.manage"))
        self.assertFalse(security.has_permission("admin", "balance.manage"))
        self.assertFalse(security.has_permission("operator", "balance.manage"))

    def test_colliding_old_schema_version(self):
        old = connect(Path(self.tmp.name) / "legacy.db")
        try:
            for statement in split_statements((APP / "db" / "schema.sql").read_text(encoding="utf-8")):
                old.execute(statement)
            old.execute("INSERT INTO schema_version VALUES (3, '2026-01-01', 'legacy branch v3')")
            old.execute("INSERT INTO user_account (id,login_name,display_name,role,status,password_hash,password_salt,password_algo,password_iter,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        ("legacy-user", "legacy", "历史用户", "operator", "active", "preserved-hash", "preserved-salt", "pbkdf2_sha256", 1000, "2026-01-01"))
            bootstrap(old)
            self.assertTrue(old.table_exists("recognition_task"))
            self.assertIn("employee_no", old.column_names("user_account"))
            self.assertTrue(old.table_exists("record_revision"))
            self.assertEqual(bootstrap(old)["applied"], [])
            self.assertEqual(old.scalar("SELECT description FROM schema_version WHERE version=3"), "legacy branch v3")
            self.assertEqual(old.scalar("SELECT password_hash FROM user_account WHERE id='legacy-user'"), "preserved-hash")
            self.assertTrue(list((Path(self.tmp.name) / "backups").glob("legacy.before-migrate.*.db")))
        finally: old.close_all()

    def test_future_database_refused(self):
        self.db.execute("INSERT INTO schema_version VALUES (99, '2026-01-01', 'future')")
        with self.assertRaises(DatabaseError): bootstrap(self.db)
        self.assertEqual(self.db.scalar("SELECT MAX(version) FROM schema_version"), 99)

    def test_unknown_old_structure_rolls_back(self):
        old = connect(Path(self.tmp.name) / "unknown.db")
        try:
            for statement in split_statements((APP / "db" / "schema.sql").read_text(encoding="utf-8")):
                old.execute(statement)
            old.execute("INSERT INTO schema_version VALUES (3, '2026-01-01', 'unknown branch')")
            old.execute("CREATE TABLE recognition_task (id TEXT)")
            with self.assertRaises(DatabaseError): bootstrap(old)
            self.assertNotIn("updated_at", old.column_names("verification"))
            self.assertEqual(old.scalar("SELECT MAX(version) FROM schema_version"), 3)
        finally: old.close_all()


if __name__ == "__main__":
    unittest.main(verbosity=2)
