"""回归测试。"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from api import routes as api_routes                       # noqa: E402
from api.request import Request                            # noqa: E402
from db import bootstrap, connect                          # noqa: E402
from models import accounts as accounts_model              # noqa: E402
from models import corrections as correction_model         # noqa: E402
from services import verification as verification_service  # noqa: E402
from services.errors import ConflictError, ValidationError  # noqa: E402

TEMP = APP / ".cache" / "p2test"
DB_PATH = TEMP / "balance.db"

passed = 0
failed = 0


def check(label: str, ok: bool, detail: str = "") -> None:
    global passed, failed
    if ok:
        passed += 1
        print(f"  鉁?{label}" + (f"  鈥斺€?{detail}" if detail else ""))
    else:
        failed += 1
        print(f"  鉂?{label}" + (f"  鈥斺€?{detail}" if detail else ""))


def section(title: str) -> None:
    print("\n" + "=" * 76)
    print(title)
    print("=" * 76)


try:
    if TEMP.exists():
        shutil.rmtree(TEMP)
    TEMP.mkdir(parents=True)
    import subprocess
    env = dict(__import__("os").environ)
    env["BALANCE_DATA_DIR"] = str(TEMP)
    seed = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "db.seed_demo", "--with-records"],
        cwd=str(APP), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace")
    if seed.returncode != 0:
        print(seed.stdout, seed.stderr)
        raise SystemExit(1)

    db = connect(DB_PATH)
    bootstrap(db)
    operator = accounts_model.find_by_login(db, "liyi")
    reviewer = accounts_model.find_by_login(db, "qiyi")

    section("鈶?浣跨敤鍓嶆潯浠朵笌鏀捐鐘舵€?")
    pending = db.query_one(
        "SELECT * FROM verification WHERE status='pending_review' "
        "AND operator_id=? ORDER BY record_no DESC LIMIT 1", (operator["id"],))
    payload = verification_service.set_conditions(
        db, actor=reviewer, record_id=pending["id"],
        cleanliness="ok", level_status="ok",
        inner_calib_result="pass", outer_calib_result="pass",
        abnormal_note=None)
    check("寰呭鏍歌褰曞彲鐢卞鏍镐汉鍛樿ˉ褰曟潯浠?",
          payload["record"]["releaseStatus"] == "usable",
          payload["record"]["releaseStatus"])
    check("  鍥涢」鏉′欢宸茶繑鍥?",
          payload["record"]["extra"]["cleanliness"] == "ok"
          and payload["record"]["extra"]["outerCalibResult"] == "pass")

    payload = verification_service.set_conditions(
        db, actor=reviewer, record_id=pending["id"],
        cleanliness="abnormal", level_status="ok",
        inner_calib_result="pass", outer_calib_result="pass",
        abnormal_note="鍙伴潰鏈夋畫鐣?")
    check("娓呮磥寮傚父 鈫?unusable",
          payload["record"]["releaseStatus"] == "unusable",
          payload["record"]["releaseStatus"])

    try:
        verification_service.set_conditions(
            db, actor=reviewer, record_id=pending["id"],
            cleanliness="bad", level_status="ok",
            inner_calib_result="pass", outer_calib_result="pass")
        check("闈炴硶鏉′欢鍙栧€艰鎷掔粷", False, "绔熺劧鎴愬姛")
    except ValidationError as exc:
        check("闈炴硶鏉′欢鍙栧€艰鎷掔粷", True, str(exc)[:50])

    payload = verification_service.update_record_remark(
        db, actor=operator, record_id=pending["id"], remark="鎻愪氦鍚庝慨鏀圭殑澶囨敞")
    check("寰呭鏍告湡闂村彲淇敼澶囨敞",
          payload["record"]["remark"] == "鎻愪氦鍚庝慨鏀圭殑澶囨敞"
          and payload["record"]["status"] == "pending_review",
          str(payload["record"]["remark"]))
    check("  淇敼澶囨敞鍚庣増鏈鍔?", payload["record"]["versionNo"] >= 2,
          str(payload["record"]["versionNo"]))

    section("鈶?鍙楁帶鏇存鐢宠涓庡鎵?")
    confirmed = db.query_one(
        "SELECT * FROM verification WHERE status='confirmed' "
        "AND operator_id=? ORDER BY record_no DESC LIMIT 1", (operator["id"],))
    request = verification_service.request_correction(
        db, actor=operator, record_id=confirmed["id"],
        reason="澶囨敞鍐欓敊锛屼娇鐢ㄥ墠鏉′欢婕忓～",
        changes={
            "remark": "鏇存鍚庣殑澶囨敞",
            "cleanliness": "ok",
            "levelStatus": "ok",
            "innerCalibResult": "pass",
            "outerCalibResult": "pass",
        })
    check("宸茬‘璁よ褰曞彲鐢宠鏇存", request["status"] == "pending",
          request["status"])
    check("  鐢宠鍐呭琚В鏋?", request["changes"]["remark"] == "鏇存鍚庣殑澶囨敞")

    try:
        verification_service.request_correction(
            db, actor=operator, record_id=confirmed["id"],
            reason="閲嶅鐢宠", changes={"remark": "x"})
        check("鍚屼竴璁板綍涓嶈兘閲嶅鐢宠", False, "绔熺劧鎴愬姛")
    except ConflictError as exc:
        check("鍚屼竴璁板綍涓嶈兘閲嶅鐢宠", True, str(exc)[:50])

    listed = verification_service.list_corrections(
        db, actor=reviewer, status="pending")
    check("澶嶆牳浜哄憳鑳界湅寰呭鎵圭敵璇?", listed["total"] >= 1, str(listed["total"]))

    result = verification_service.decide_correction(
        db, actor=reviewer, correction_id=request["id"],
        approve=True, note="鍚屾剰鏇存")
    check("鎵瑰噯鍚庤褰曚粛鏄?confirmed", result["record"]["status"] == "confirmed")
    check("  澶囨敞宸叉洿姝?", result["record"]["remark"] == "鏇存鍚庣殑澶囨敞")
    check("  浣跨敤鍓嶆潯浠跺凡鍐欏叆", result["record"]["releaseStatus"] == "usable",
          str(result["record"]["releaseStatus"]))
    check("  鐗堟湰鍙峰鍔?", result["record"]["versionNo"] >= 2,
          str(result["record"]["versionNo"]))
    check("  鐗堟湰鐥曡抗鍖呭惈鍙楁帶鏇存",
          any(v["change_type"] == "correct" for v in result["record"]["versions"]))
    check("  鐢宠宸叉爣璁颁负 approved",
          correction_model.find(db, request["id"])["status"] == "approved")
    check("  瀹¤鏈夊彈鎺ф洿姝ｈ褰?",
          db.query_one("SELECT * FROM audit_log WHERE action='controlled_correction' "
                       "ORDER BY occurred_at DESC LIMIT 1") is not None)

    section("鈶?璺敱涓庨〉闈?")
    check("鏉′欢鎺ュ彛宸叉敞鍐?",
          api_routes.find_route("POST", "/api/records/abc/conditions") is not None)
    check("鏇存鐢宠鎺ュ彛宸叉敞鍐?",
          api_routes.find_route("POST", "/api/records/abc/corrections") is not None)
    check("鏇存瀹℃壒鎺ュ彛宸叉敞鍐?",
          api_routes.find_route("POST", "/api/corrections/abc/approve") is not None)
    check("鏇存鍒楄〃鎺ュ彛宸叉敞鍐?",
          api_routes.find_route("GET", "/api/corrections") is not None)

    db.close()
finally:
    shutil.rmtree(TEMP, ignore_errors=True)

print("\n" + "=" * 76)
print(f"閫氳繃 {passed} 椤癸紝澶辫触 {failed} 椤?")
print("=" * 76)
raise SystemExit(1 if failed else 0)

