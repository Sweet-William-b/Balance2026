"""无声候选预填的分组、精度、旧草稿、确认与提交回归。"""
import sys
import tempfile
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
from db import bootstrap, connect
from db.seed_demo import seed_database
from models import verification as model
from services import verification, measurement_review
from services.errors import ConflictError
from api.request import Request
from api.v1.records_api import get_record


class VisualPrefillTests(unittest.TestCase):
    def setUp(self):
        (APP / ".cache").mkdir(exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=APP / ".cache", prefix="prefill-")
        self.db = connect(Path(self.tmp.name) / "balance.db")
        bootstrap(self.db)
        seed_database(self.db)
        self.owner = self.db.query_one("SELECT * FROM user_account WHERE login_name='operator'")
        self.balance = self.db.query_one("SELECT * FROM balance ORDER BY serial_no LIMIT 1")
        self.weights = self.db.query_one("SELECT * FROM weight_set ORDER BY set_no LIMIT 1")

    def tearDown(self):
        self.db.close_all()
        self.tmp.cleanup()

    def create(self, counts=(2, 2, 5)):
        candidates = []
        for display, unit, count in zip(("200.00060", "50000.20", "10000.070"), ("g", "mg", "mg"), counts):
            for _ in range(count):
                index = len(candidates) + 1
                candidates.append({"candidate_id": f"visual-{index}", "display_value": display,
                    "display_unit": unit, "display_reading_timestamp": index * 10,
                    "measured_value": float(display) / (1000 if unit == "mg" else 1),
                    "start": index * 10 - 3, "end": index * 10 + 2,
                    "separation_evidence": "independence_not_proven", "needs_review": True})
        return verification.create_from_run(self.db, actor=self.owner,
            balance_id=self.balance["id"], weight_set_id=self.weights["id"],
            video_start_time="2026-11-23T10:00:00+08:00", allow_incomplete=True,
            result={"measurements": [], "recognition_mode": "visual_candidates", "visual_candidates": candidates})

    def test_partial_prefill_preserves_units_slots_and_extra_candidates(self):
        data = self.create()
        rid = data["record"]["id"]
        self.assertEqual([r["seq"] for r in data["measurements"]], [1, 2, 4, 5, 7, 8, 9])
        self.assertTrue(all(r["isPrefilled"] and r["needsReview"] for r in data["measurements"]))
        self.assertEqual(data["measurements"][2]["rawDisplayValue"], "50000.20")
        self.assertEqual(data["measurements"][2]["rawDisplayUnit"], "mg")
        self.assertEqual(data["measurements"][2]["normalizedGText"], "50.0002")
        self.assertEqual(data["measurements"][4]["rawDisplayValue"], "10000.070")
        self.assertEqual(len(data["record"]["visualCandidates"]), 9)
        request = Request(db=self.db, method="GET", path=f"/api/v1/records/{rid}",
                          body={"_params": {"id": rid}}, actor=self.owner)
        _, mobile = get_record(request)
        self.assertEqual(sum(bool(row.get("prefilled")) for row in mobile["measurements"]), 7)
        self.assertEqual([r["measurement_seq"] for r in mobile["measurements"] if r["raw_value"] is None], [3, 6])
        self.assertEqual(model.measurements_of(self.db, rid), [])
        self.db.close_all()
        self.db = connect(Path(self.tmp.name) / "balance.db")
        again = verification.get_record(self.db, rid, actor=self.owner)
        self.assertEqual(again["measurements"], data["measurements"])
        self.assertEqual(again["record"]["versionNo"], 1)

    def test_confirmation_saves_original_candidates_and_allows_submission(self):
        data = self.create((3, 3, 3))
        rid = data["record"]["id"]
        with self.assertRaises(ConflictError):
            verification.submit_record(self.db, actor=self.owner, record_id=rid)
        edits = [{"seq": row["seq"], "rawDisplayValue": row["rawDisplayValue"],
                  "rawDisplayUnit": row["rawDisplayUnit"], "videoOffsetSec": row["videoOffsetSec"],
                  "candidateId": row["candidateId"]} for row in data["measurements"]]
        fixed = measurement_review.edit_measurements(self.db, actor=self.owner, record_id=rid,
            edits=edits, reason="逐项回看录像确认预填", expected_version=1)
        self.assertEqual(len(model.measurements_of(self.db, rid)), 9)
        self.assertTrue(all(not r["needsReview"] for r in fixed["measurements"]))
        self.assertTrue(all(r["original"]["candidate"] for r in fixed["measurements"]))
        verification.set_conditions(self.db, actor=self.owner, record_id=rid,
            cleanliness="ok", level_status="ok", inner_calib_result="pass", outer_calib_result="pass")
        submitted = verification.submit_record(self.db, actor=self.owner, record_id=rid)
        self.assertEqual(submitted["record"]["status"], "pending_review")

    def test_manual_values_are_preserved_and_bad_candidates_are_skipped(self):
        data = self.create()
        rid = data["record"]["id"]
        measurement_review.edit_measurements(self.db, actor=self.owner, record_id=rid,
            edits=[{"seq": 1, "rawDisplayValue": "200.00100", "rawDisplayUnit": "g",
                    "videoOffsetSec": 10, "candidateId": "visual-1"}], reason="已核对第1次", expected_version=1)
        again = verification.get_record(self.db, rid, actor=self.owner)
        self.assertEqual(again["measurements"][0]["rawDisplayValue"], "200.00100")
        self.assertFalse(again["measurements"][0]["needsReview"])
        self.assertEqual(sum(bool(r.get("isPrefilled")) for r in again["measurements"]), 6)
        weights = again["record"]["snapshot"]["weights"]
        invalid = [{"candidate_id": str(i), "display_unit": "g", "display_value": value,
                    "display_reading_timestamp": i} for i, value in enumerate(("NaN", "Infinity", "1e2", "500", "-20"), 1)]
        self.assertEqual(verification._visual_prefill({"status": "draft"}, invalid, weights, []), [])
        self.assertEqual(verification._visual_prefill({"status": "confirmed"}, data["record"]["visualCandidates"], weights, []), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
