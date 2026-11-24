"""浏览器验收专用合成库，只写 app-ui/.cache/browser-acceptance。"""
import json
import sys
from pathlib import Path
APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "tests"))
sys.path.insert(0, str(APP))
from db import connect, bootstrap
from db.seed_demo import seed_database
from verify_acceptance import AcceptanceTests
from services import verification as service

folder = APP / ".cache" / "browser-acceptance"
folder.mkdir(parents=True, exist_ok=True)
db = connect(folder / "balance.db")
bootstrap(db)
seed_database(db)
db.execute("UPDATE balance SET department='浏览器合成测试' WHERE department IS NULL OR trim(department)=''")
case = AcceptanceTests()
case.db = db
case.op = db.query_one("SELECT * FROM user_account WHERE login_name='operator'")
case.rv = db.query_one("SELECT * FROM user_account WHERE login_name='reviewer'")
case.balance = db.query_one("SELECT * FROM balance ORDER BY serial_no LIMIT 1")
case.ws = db.query_one("SELECT * FROM weight_set ORDER BY set_no LIMIT 1")
print_result = case.result()
print_result["measurements"][3].update(display_value="50000.05", display_unit="mg", measured_value=50.00005)
confirmed = case.confirm(case.create(print_result))
second = service.create_from_run(db, actor=case.op, result=case.result(), weight_set_id=case.ws["id"],
    video_start_time="2026-11-11T10:00:00+08:00")
case.confirm(second)
draft_result = case.result(.1)
draft_result.update(
    recognition_mode="speech_events",
    warnings=["speech_visual_evidence_count_mismatch"],
    unconfirmed_tail={"display_value": "2000.070", "display_unit": "mg", "timestamp": 43.5,
                      "status": "insufficient_stable_evidence", "needs_review": True},
    visual_candidates=[{"candidate_id": "visual-1", "display_value": "200.0000",
                        "display_unit": "g", "measured_value": 200, "start": 10, "end": 15,
                        "separation_evidence": "independence_not_proven"}],
)
draft = case.create(draft_result)
case.conditions(draft["record"]["id"])
pending = case.create()
case.conditions(pending["record"]["id"])
pending = service.submit_record(db, actor=case.op, record_id=pending["record"]["id"])
prefill_candidates = [{"candidate_id": f"prefill-{index}", "display_value": item["display_value"],
    "display_unit": item["display_unit"], "measured_value": item["measured_value"],
    "display_reading_timestamp": item["display_reading_timestamp"],
    "start": item["display_reading_timestamp"] - 3, "end": item["display_reading_timestamp"] + 2,
    "separation_evidence": "independence_not_proven"}
    for index, item in enumerate(case.result()["measurements"], 1)]
prefill = service.create_from_run(db, actor=case.op, balance_id=case.balance["id"],
    weight_set_id=case.ws["id"], video_start_time="2026-11-10T10:00:00+08:00", allow_incomplete=True,
    result={"measurements": [], "recognition_mode": "visual_candidates", "visual_candidates": prefill_candidates})
info = {"confirmed": confirmed["record"]["id"], "draft": draft["record"]["id"],
        "pending": pending["record"]["id"], "prefill": prefill["record"]["id"], "balance": case.balance["id"]}
silent_path = APP / ".cache/acceptance-real-videos/case-4/result.json"
if silent_path.is_file():
    silent_result = json.loads(silent_path.read_text(encoding="utf-8"))
    silent = service.create_from_run(db, actor=case.op, result=silent_result, balance_id=case.balance["id"],
        weight_set_id=case.ws["id"], video_start_time="2026-11-10T10:00:00+08:00", allow_incomplete=True)
    info["silent"] = silent["record"]["id"]
(folder / "fixture.json").write_text(json.dumps(info), encoding="utf-8")
db.close_all()
print(json.dumps(info))
