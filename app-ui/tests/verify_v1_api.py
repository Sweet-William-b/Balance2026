"""回归测试。"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from db import connect                                   # noqa: E402
from db.migrate import bootstrap                         # noqa: E402
from models import accounts as accounts_model            # noqa: E402
from models import weights as weights_model              # noqa: E402
from services import balances as balances_service        # noqa: E402
from services import verification as verification_service  # noqa: E402
from services.security import DEFAULT_PASSWORD           # noqa: E402

TEMP = APP / ".cache" / "v1apitest"
DB_PATH = TEMP / "balance.db"
PORT = 8802
BASE = f"http://127.0.0.1:{PORT}"

passed = 0
failed = 0
proc = None
logfile = None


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


def request(method: str, path: str, *, body=None, token=None,
            headers=None, raw=None, content_type="application/json"):
    url = BASE + path
    data = raw
    if body is not None:
        data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", content_type)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    for name, value in (headers or {}).items():
        req.add_header(name, value)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = resp.read().decode("utf-8")
            return resp.status, json.loads(payload) if payload else {}, dict(resp.headers)
    except urllib.error.HTTPError as exc:
        payload = exc.read().decode("utf-8")
        try:
            return exc.code, json.loads(payload), dict(exc.headers)
        except json.JSONDecodeError:
            return exc.code, {"_raw": payload[:200]}, dict(exc.headers)


def login(username: str, password: str = DEFAULT_PASSWORD):
    status, payload, _ = request("POST", "/api/v1/auth/login",
                                 body={"username": username, "password": password})
    return status, payload


def wait_for_server(timeout: float = 40.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            return False
        try:
            with socket.create_connection(("127.0.0.1", PORT), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.25)
    return False


# --------------------------------------------------------------------------- #
try:
    if TEMP.exists():
        shutil.rmtree(TEMP)
    TEMP.mkdir(parents=True)

    section("鈶?鍑嗗婕旂ず鏁版嵁骞跺惎鍔ㄦ湇鍔★紙鍏抽棴宸ヤ綔绾跨▼锛?")
    ffmpeg = APP.parent / "tools" / "ffmpeg" / "ffmpeg.exe"
    video_path = TEMP / "test.mp4"
    if ffmpeg.is_file():
        subprocess.run(
            [str(ffmpeg), "-hide_banner", "-loglevel", "error",
             "-f", "lavfi", "-i", "color=c=black:s=320x240:d=1",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-y", str(video_path)],
            check=False, capture_output=True)
    check("娴嬭瘯瑙嗛宸茬敓鎴?", video_path.is_file(),
          str(video_path))

    env = dict(os.environ)
    env["BALANCE_DATA_DIR"] = str(TEMP)
    env["BALANCE_TASK_WORKER"] = "0"
    env["PYTHONIOENCODING"] = "utf-8"
    seed = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "db.seed_demo", "--with-records"],
        cwd=str(APP), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace")
    check("婕旂ず鏁版嵁鍐欏叆鎴愬姛", seed.returncode == 0, seed.stdout.strip()[:80])

    logfile = open(TEMP / "server.log", "wb")
    proc = subprocess.Popen(
        [sys.executable, "-X", "utf8", "server.py", "--port", str(PORT)],
        cwd=str(APP), env=env, stdout=logfile, stderr=subprocess.STDOUT)
    up = wait_for_server()
    check("鏈嶅姟宸茬洃鍚?", up, f"绔彛 {PORT}")
    if not up:
        logfile.flush()
        print((TEMP / "server.log").read_text(encoding="utf-8", errors="replace")[-1500:])
        raise SystemExit(1)

    section("鈶?鍋ュ悍妫€鏌ヤ笌閿欒浣?")
    status, payload, headers = request("GET", "/api/v1/health")
    check("GET /health 鈫?200锛屾棤闇€鐧诲綍", status == 200, f"status={status}")
    check("  杩斿洖 status=ok", payload.get("status") == "ok")
    request_id = headers.get("X-Request-Id") or headers.get("x-request-id")
    check("  甯?X-Request-Id", bool(request_id) and request_id.startswith("req_"),
          str(request_id))

    status, payload, _ = request("POST", "/api/v1/auth/login",
                                 body={"username": "operator", "password": "wrong"})
    check("瀵嗙爜閿欒 鈫?401", status == 401, f"status={status}")
    check("  鍗忚閿欒浣?", isinstance(payload.get("error"), dict)
          and payload["error"].get("code") == "AUTH_REQUIRED",
          str(payload)[:100])
    check("  甯?request_id", bool(payload.get("request_id")))
    check("  retryable=false", payload["error"].get("retryable") is False)

    status, payload, _ = request("POST", "/api/v1/auth/login",
                                 raw=b"{bad", content_type="application/json")
    check("闈炴硶 JSON 鈫?400", status == 400, f"status={status}")
    check("  閿欒鐮?INVALID_REQUEST",
          payload.get("error", {}).get("code") == "INVALID_REQUEST")

    status, payload, _ = request("POST", "/api/v1/auth/login",
                                 body={"username": "operator"})
    check("缂哄瓧娈?鈫?422", status == 422, f"status={status}")
    check("  閿欒鐮?INVALID_ARGUMENT",
          payload.get("error", {}).get("code") == "INVALID_ARGUMENT")

    status, payload, _ = request("GET", "/api/v1/nonexistent")
    check("鏈煡鎺ュ彛 鈫?404", status == 404, f"status={status}")
    check("  閿欒鐮?NOT_FOUND",
          payload.get("error", {}).get("code") == "NOT_FOUND")

    section("鈶?鐧诲綍銆佸綋鍓嶄汉鍛樸€侀€€鍑?")
    status, payload = login("liyi")
    check("鐧诲綍鎴愬姛 鈫?200", status == 200, f"status={status}")
    token = payload.get("access_token")
    check("  杩斿洖 access_token", bool(token))
    check("  token_type=Bearer", payload.get("token_type") == "Bearer")
    check("  杩斿洖 expires_at", bool(payload.get("expires_at")))
    user = payload.get("user") or {}
    check("  user 鍚?name / roles / permissions",
          bool(user.get("name")) and user.get("roles") == ["operator"]
          and "task:create" in (user.get("permissions") or []),
          str(user))

    status, me, _ = request("GET", "/api/v1/auth/me", token=token)
    check("GET /auth/me 鈫?200", status == 200, f"status={status}")
    check("  涓庣櫥褰曡繑鍥炰竴鑷?", me.get("id") == user.get("id"))

    status, payload, _ = request("GET", "/api/v1/auth/me")
    check("鏃?Token 鈫?401", status == 401, f"status={status}")
    status, payload, _ = request("GET", "/api/v1/auth/me", token="x" * 64)
    check("鍧?Token 鈫?401", status == 401, f"status={status}")

    section("鈶?涓婁紶绛栫暐銆佸ぉ骞炽€佺牆鐮佸瑁?")
    status, policy, _ = request("GET", "/api/v1/upload-policy", token=token)
    check("GET /upload-policy 鈫?200", status == 200, f"status={status}")
    check("  鎵╁睍鍚嶅寘鍚?.mp4/.mov/.m4v",
          set(policy.get("allowed_extensions") or [])
          >= {".mp4", ".mov", ".m4v"}, str(policy.get("allowed_extensions")))
    check("  澶у皬涓婇檺 2GB", policy.get("max_file_size_bytes") == 2 * 1024 ** 3)
    check("  鏃堕暱闄愬埗涓?null", policy.get("max_duration_seconds") is None)

    status, balances, _ = request("GET", "/api/v1/balances", token=token)
    check("GET /balances 鈫?200", status == 200, f"status={status}")
    items = balances.get("items") or []
    check("  杩斿洖婕旂ず澶╁钩", len(items) == 2, str(len(items)))
    check("  瀛楁 id/name/model",
          all(item.get("id") and item.get("name") and item.get("model") is not None
              for item in items))
    balance_id = items[0]["id"]

    status, sets, _ = request("GET", "/api/v1/weight-sets", token=token)
    check("GET /weight-sets 鈫?200", status == 200, f"status={status}")
    set_items = sets.get("items") or []
    check("  杩斿洖婕旂ず濂楄", len(set_items) == 2, str(len(set_items)))
    weight_set_id = set_items[0]["id"]

    status, payload = login("admin")
    admin_token = payload.get("access_token")
    status, payload, _ = request("GET", "/api/v1/balances", token=admin_token)
    check("绠＄悊鍛樿澶╁钩 鈫?403", status == 403, f"status={status}")
    check("  閿欒鐮?FORBIDDEN",
          payload.get("error", {}).get("code") == "FORBIDDEN")

    section("鈶?璁板綍鍒楄〃涓庤鎯?")
    status, records, _ = request("GET", "/api/v1/records", token=token)
    check("GET /records 鈫?200", status == 200, f"status={status}")
    check("  妫€楠屼汉鍛樺彲鐪嬪叏閮?9 鏉¤褰?", records.get("total") == 9,
          str(records.get("total")))
    check("  鍒嗛〉瀛楁榻愬叏",
          all(key in records for key in ("items", "page", "page_size", "total")))

    status, pass_rows, _ = request(
        "GET", "/api/v1/records?overall_result=pass", token=token)
    check("overall_result=pass 鍙瓫閫?", pass_rows.get("total") >= 1,
          str(pass_rows.get("total")))
    check("  items 缁撹閮芥槸 pass",
          all(item["overall_result"] == "pass"
              for item in pass_rows.get("items") or []))

    record = (records.get("items") or [])[0]
    record_id = record["record_id"]
    status, detail, _ = request(
        "GET", f"/api/v1/records/{record_id}", token=token)
    check("GET /records/{id} 鈫?200", status == 200, f"status={status}")
    check("  涔濇鏄庣粏", len(detail.get("measurements") or []) == 9,
          str(len(detail.get("measurements") or [])))
    first = detail["measurements"][0]
    check("  鍘熷绀哄€兼槸瀛楃涓?", isinstance(first.get("raw_value"), str),
          str(first.get("raw_value")))
    check("  鍒ゅ畾鍊兼槸瀛楃涓?", isinstance(first.get("normalized_value_g"), str),
          str(first.get("normalized_value_g")))
    check("  闄愬€兼槸瀛楃涓?", isinstance(first.get("lower_limit_g"), str)
          and isinstance(first.get("upper_limit_g"), str))
    check("  杩斿洖 record_status / overall_result / last_updated",
          detail.get("record_status") in
          ("draft", "pending_review", "returned", "confirmed")
          and "overall_result" in detail and bool(detail.get("last_updated")))
    check("  浣跨敤鍓嶆潯浠跺瓧娈靛瓨鍦ㄤ笖涓?null",
          detail.get("cleaning_status") is None
          and detail.get("level_status") is None
          and detail.get("internal_calibration_result") is None
          and detail.get("external_calibration_result") is None)

    # 涔濇缂烘祴琛?null锛氱敤鏈嶅姟灞傜洿鎺ョ敓鎴愪竴浠戒笉瀹屾暣鑽夌
    db = connect(DB_PATH)
    actor = accounts_model.find_by_login(db, "liyi")
    weights = weights_model
    weight_items = weights.items_of(db, weight_set_id)
    nominals = [item["nominal_g"] for item in weight_items]
    partial = {
        "balance_id": "DZTP170911C",
        "time_origin": {"status": "date_only", "calendar_date": "2026-10-24"},
        "measurements": [
            {"status": "matched", "standard_value_g": 200.0,
             "display_value": "200.0001", "display_unit": "g",
             "display_decimal_places": 4, "measured_value": 200.0001,
             "display_reading_timestamp": 15.0, "confidence": 0.9},
            {"status": "matched", "standard_value_g": 200.0,
             "display_value": "200.0002", "display_unit": "g",
             "display_decimal_places": 4, "measured_value": 200.0002,
             "display_reading_timestamp": 30.0, "confidence": 0.9},
            {"status": "matched", "standard_value_g": 50.0,
             "display_value": "50.0001", "display_unit": "g",
             "display_decimal_places": 4, "measured_value": 50.0001,
             "display_reading_timestamp": 45.0, "confidence": 0.9},
            {"status": "matched", "standard_value_g": 10.0,
             "display_value": "10.0000", "display_unit": "g",
             "display_decimal_places": 4, "measured_value": 10.0000,
             "display_reading_timestamp": 60.0, "confidence": 0.9},
        ],
    }
    partial_record = verification_service.create_from_run(
        db, actor=actor, result=partial, weight_set_id=weight_set_id,
        video_start_time="2026-10-24T10:00:00+08:00",
        allow_incomplete=True, verified_on="2026-10-24")
    partial_id = partial_record["record"]["id"]
    check("涓嶅畬鏁磋瘑鍒篃鐢熸垚鑽夌", partial_record["record"]["status"] == "draft")
    check("  鎬讳綋缁撹涓?null",
          partial_record["record"]["overallResult"] is None,
          str(partial_record["record"]["overallResult"]))
    db.close()

    status, partial_detail, _ = request(
        "GET", f"/api/v1/records/{partial_id}", token=token)
    slots = partial_detail.get("measurements") or []
    check("璇︽儏琛ユ弧涔濇", len(slots) == 9, str(len(slots)))
    missing = [slot for slot in slots if slot.get("raw_value") is None]
    check("  缂烘祴妲戒綅涓?null + needs_review", len(missing) == 5,
          f"missing={len(missing)}")
    check("  缂烘祴寮傚父鏍囪涓?missing",
          all("missing" in slot.get("anomalies", []) for slot in missing))
    check("  缂烘祴鍒ゅ畾涓?null",
          all(slot.get("item_result") is None for slot in missing))
    check("  鎬婚噺缁撹涓?null", partial_detail.get("overall_result") is None)

    # 浜旂牆鐮佸瑁咃細涓€娆″彧鐢ㄥ叾涓?3 涓?    db = connect(DB_PATH)
    actor = accounts_model.find_by_login(db, "liyi")
    five = balances_service.create_weight_set(
        db, actor=actor, set_no="TEST-5",
        nominals=[100, 50, 20, 10, 2], note="浜旂牆鐮佺粍鍚?")
    group_values = (
        (100.0, ("100.0001", "100.0002", "100.0001")),
        (50.0, ("50.0001", "50.0001", "50.0002")),
        (20.0, ("20.0000", "20.0001", "20.0000")),
    )
    three_of_five = []
    for nominal, values in group_values:
        for display in values:
            three_of_five.append({
                "status": "matched", "standard_value_g": nominal,
                "display_value": display, "display_unit": "g",
                "display_decimal_places": 4, "measured_value": float(display),
                "display_reading_timestamp": 15.0 * len(three_of_five),
                "confidence": 0.95,
            })
    five_record = verification_service.create_from_run(
        db, actor=actor,
        result={"balance_id": "DZTP170911C",
                "time_origin": {"status": "date_only",
                                "calendar_date": "2026-10-24"},
                "measurements": three_of_five},
        weight_set_id=five["id"],
        video_start_time="2026-10-24T11:00:00+08:00",
        allow_incomplete=True, verified_on="2026-10-24")
    snapshot_weights = five_record["record"]["snapshot"]["weights"]
    check("浜旂牆鐮佸瑁呭彲浠ョ敓鎴愭湰娆′笁缁勭殑璁板綍",
          len(snapshot_weights) == 3,
          str([w["nominal_g"] for w in snapshot_weights]))
    check("  蹇収鍙喕缁撴湰娆′娇鐢ㄧ殑 100/50/20",
          sorted(float(w["nominal_g"]) for w in snapshot_weights)
          == [20.0, 50.0, 100.0],
          str([w["nominal_g"] for w in snapshot_weights]))

    # 濂楄瀵逛笉涓婁篃鍏佽鐢熸垚骞舵彁浜わ細绯荤粺璁板綍鈥滈€変腑鐨勫瑁呪€濆拰鈥滃疄闄呮祴鍒扮殑鏍囩О鍊尖€濓紝
    # Allow a record even when the selected set does not match the measured weights.
    mismatch = []
    for nominal, display in ((100.0, "100.0001"), (50.0, "50.0001"),
                             (7.0, "7.0001")):
        for _ in range(3):
            mismatch.append({
                "status": "matched", "standard_value_g": nominal,
                "display_value": display, "display_unit": "g",
                "display_decimal_places": 4, "measured_value": float(display),
                "display_reading_timestamp": 15.0 * len(mismatch),
                "confidence": 0.95,
            })
    from services.errors import ValidationError
    try:
        verification_service.create_from_run(
            db, actor=actor, result={"balance_id": "DZTP170911C", "measurements": mismatch},
            weight_set_id=five["id"], video_start_time="2026-10-24T11:10:00+08:00", allow_incomplete=True)
    except ValidationError:
        check("砝码不属于选定套装时拒绝生成记录", True)
    else:
        check("砝码不属于选定套装时拒绝生成记录", False)
    db.close()

    section("鈶?浠诲姟锛氱綉椤垫湰鍦拌矾寰勩€佸箓绛夈€佹煡璇?")
    client_id = "webtest-" + uuid.uuid4().hex[:8]
    body = {
        "client_request_id": client_id,
        "balance_id": balance_id,
        "weight_set_id": weight_set_id,
        "department": "鍖栧瀹?",
        "video_start_time": "2026-10-24T15:30:00+08:00",
        "video_path": str(video_path),
    }
    status, payload, _ = request("POST", "/api/v1/tasks/local",
                                 token=token, body=body)
    check("POST /tasks/local 鈫?201", status == 201, f"status={status}")
    task_id = payload.get("task_id")
    check("  status=queued", payload.get("status") == "queued")
    check("  stage=queued", payload.get("stage") == "queued")
    check("  record_id=null", payload.get("record_id") is None)
    check("  杩斿洖 created_at", bool(payload.get("created_at")))

    status, again, _ = request("POST", "/api/v1/tasks/local",
                               token=token, body=body)
    check("鐩稿悓 client_request_id 閲嶈瘯杩斿洖鍚屼竴浠诲姟",
          status == 201 and again.get("task_id") == task_id,
          f"status={status}")

    conflict = dict(body)
    conflict["department"] = "鍒嗘瀽瀹?"
    status, payload, _ = request("POST", "/api/v1/tasks/local",
                                 token=token, body=conflict)
    check("鍚屼竴 id 鍐呭涓嶅悓 鈫?409", status == 409, f"status={status}")
    check("  閿欒鐮?CONFLICT",
          payload.get("error", {}).get("code") == "CONFLICT")

    status, task, _ = request("GET", f"/api/v1/tasks/{task_id}", token=token)
    check("GET /tasks/{id} 鈫?200", status == 200, f"status={status}")
    check("  杩斿洖 task_id/status/stage", task.get("task_id") == task_id
          and task.get("status") in ("queued", "processing"))
    check("  GET 浠诲姟甯﹁瘑鍒枃瀛楁祦瀛楁", isinstance(task.get("stream"), list),
          str(type(task.get("stream"))))

    status, tasks, _ = request("GET", "/api/v1/tasks?page=1&page_size=10",
                               token=token)
    check("GET /tasks 鈫?200", status == 200, f"status={status}")
    check("  鍒嗛〉缁撴瀯", all(key in tasks for key in
                          ("items", "page", "page_size", "total")))
    check("  鍖呭惈鍒氬垱寤虹殑浠诲姟",
          any(item["task_id"] == task_id for item in tasks.get("items") or []))

    section("鈶?浠诲姟锛歮ultipart 涓婁紶銆佸箓绛夈€?15")
    upload_id = "mob-" + uuid.uuid4().hex[:10]
    fields = {
        "client_request_id": upload_id,
        "balance_id": balance_id,
        "weight_set_id": weight_set_id,
        "video_start_time": "2026-10-24T15:40:00+08:00",
        "department": "鍖栧瀹?",
        "source": "mobile",
    }
    file_path = video_path
    boundary = "----boundary" + uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode())
    parts.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
        f"filename=\"test.mp4\"\r\nContent-Type: video/mp4\r\n\r\n".encode())
    parts.append(file_path.read_bytes())
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    raw = b"".join(parts)
    status, payload, _ = request(
        "POST", "/api/v1/tasks", token=token, raw=raw,
        content_type=f"multipart/form-data; boundary={boundary}")
    check("multipart 涓婁紶 鈫?201", status == 201, f"status={status}")
    upload_task = payload.get("task_id")
    check("  杩斿洖 queued", payload.get("status") == "queued")

    status, again, _ = request(
        "POST", "/api/v1/tasks", token=token, raw=raw,
        content_type=f"multipart/form-data; boundary={boundary}")
    check("涓婁紶閲嶈瘯杩斿洖鍚屼竴浠诲姟",
          status == 201 and again.get("task_id") == upload_task,
          f"status={status}")

    bad = raw.replace(b'filename="test.mp4"', b'filename="bad.txt"')
    status, payload, _ = request(
        "POST", "/api/v1/tasks", token=token, raw=bad,
        content_type=f"multipart/form-data; boundary={boundary}")
    check("涓嶆敮鎸佺殑鎵╁睍鍚?鈫?415", status == 415, f"status={status}")
    check("  閿欒鐮?VIDEO_FORMAT_UNSUPPORTED",
          payload.get("error", {}).get("code") == "VIDEO_FORMAT_UNSUPPORTED")

    # 娌″甫 multipart 鐨?POST /tasks
    status, payload, _ = request("POST", "/api/v1/tasks", token=token, body={})
    check("JSON 鎵?POST /tasks 鈫?415", status == 415, f"status={status}")

    section("鈶?鏉冮檺涓庢棫鎺ュ彛")
    status, payload = login("qiyi")
    reviewer_token = payload.get("access_token")
    status, payload, _ = request("GET", "/api/v1/tasks", token=reviewer_token)
    check("澶嶆牳浜哄憳鍙浠诲姟鍒楄〃", status == 200, f"status={status}")
    check("  鑳界湅鍒版搷浣滃憳鐨勪换鍔?", payload.get("total", 0) >= 2,
          str(payload.get("total")))

    status, payload, _ = request("POST", "/api/v1/tasks/local",
                                 token=reviewer_token, body=body)
    check("澶嶆牳浜哄憳涓嶈兘鍒涘缓浠诲姟锛?03锛?", status == 403, f"status={status}")

    status, payload, _ = request("GET", "/api/v1/records", token=reviewer_token)
    check("澶嶆牳浜哄憳鍙鍏ㄩ儴璁板綍", status == 200 and payload.get("total") >= 9,
          str(payload.get("total")))

    # rejected 鈫?returned 鏄犲皠
    db = connect(DB_PATH)
    actor = accounts_model.find_by_login(db, "liyi")
    reviewer_row = accounts_model.find_by_login(db, "qiyi")
    complete_measurements = []
    for nominal, values in (
        (200.0, ("200.0001", "200.0002", "200.0001")),
        (50.0, ("50.0001", "50.0001", "50.0002")),
        (10.0, ("10.0000", "10.0001", "10.0000")),
    ):
        for display in values:
            complete_measurements.append({
                "status": "matched", "standard_value_g": nominal,
                "display_value": display, "display_unit": "g",
                "display_decimal_places": 4, "measured_value": float(display),
                "display_reading_timestamp": 15.0 * len(complete_measurements),
                "confidence": 0.95,
            })
    complete = verification_service.create_from_run(
        db, actor=actor,
        result={"balance_id": "DZTP170911C",
                "time_origin": {"status": "date_only",
                                "calendar_date": "2026-10-24"},
                "measurements": complete_measurements},
        weight_set_id=weight_set_id, verified_on="2026-10-24",
        video_start_time="2026-10-24T11:10:00+08:00")
    complete_id = complete["record"]["id"]
    verification_service.set_conditions(db, actor=actor, record_id=complete_id,
        cleanliness="ok", level_status="ok", inner_calib_result="pass", outer_calib_result="pass")
    verification_service.submit_record(db, actor=actor, record_id=complete_id)
    verification_service.reject_record(
        db, actor=reviewer_row, record_id=complete_id, reason="鑱旇皟鑷閫€鍥?")
    db.close()

    status, returned, _ = request(
        "GET", f"/api/v1/records/{complete_id}", token=token)
    check("rejected 鏄犲皠涓?returned", returned.get("record_status") == "returned",
          str(returned.get("record_status")))
    check("  閫€鍥炶鎯呬粛鏈夋€讳綋缁撹",
          returned.get("overall_result") == "pass")
    status, returned_list, _ = request(
        "GET", "/api/v1/records?record_status=returned", token=reviewer_token)
    check("record_status=returned 鍙瓫閫?", returned_list.get("total") >= 1,
          str(returned_list.get("total")))

    section("手机核对、退回重送与版本保护")
    path = f"/api/v1/records/{complete_id}"
    version = returned["version_no"]
    assert returned["measurements"][0].get("review_seq"), returned["measurements"]
    seq = returned["measurements"][0]["review_seq"]
    changes = {"version_no": version, "reason": "核对原画面后更正单位",
               "measurements": [{"seq": seq, "rawDisplayValue": "200000.2", "rawDisplayUnit": "mg"}]}
    check("本人退回记录支持编辑", {"measurements", "conditions", "submit"} <= set(returned["review_actions"]))
    for alias in ("lier", "qiyi"):
        _, login_data = login(alias)
        unauthorized = login_data["access_token"]
        status, _, _ = request("PATCH", path + "/measurements", token=unauthorized, body=changes)
        check(f"{alias} 不能写入此记录", status == 403, str(status))
    status, corrected, _ = request("PATCH", path + "/measurements", token=token, body=changes)
    check("手机修正并由电脑按 mg 换算", status == 200
          and corrected["version_no"] == version + 1
          and corrected["measurements"][0]["raw_value"] == "200000.2"
          and corrected["measurements"][0]["normalized_value_g"] == "200.0002", str(status))
    status, _, _ = request("PATCH", path + "/measurements", token=token, body=changes)
    check("过期测量版本不能覆盖", status == 409, str(status))
    status, submitted, _ = request("POST", path + "/submit", token=token,
                                  body={"version_no": corrected["version_no"]})
    check("手机将退回记录重新提交", status == 200 and submitted["record_status"] == "pending_review", str(status))
    condition_input = {
        "version_no": submitted["version_no"],
        "cleaning_status": "abnormal", "level_status": "ok",
        "internal_calibration_result": "pass", "external_calibration_result": "pass",
    }
    status, _, _ = request("PATCH", path + "/conditions", token=token, body=condition_input)
    check("异常检查必须有说明", status == 422, str(status))
    status, recalled, _ = request("PATCH", path + "/conditions", token=token,
                          body={**condition_input, "abnormal_note": "清洁异常，停用并通知维护"})
    check("手机修正待复核记录后撤回草稿", status == 200 and recalled["record_status"] == "draft"
          and recalled["daily_release_status"] == "unusable", str(status))
    status, resubmitted, _ = request("POST", path + "/submit", token=token,
                                    body={"version_no": recalled["version_no"]})
    check("修正后送审成功", status == 200 and resubmitted["record_status"] == "pending_review", str(status))
    web_path = f"/api/records/{complete_id}"
    for action, body in (("confirm", {}), ("reject", {"reason": "测试过期复核"})):
        status, _, _ = request("POST", web_path + "/" + action, token=reviewer_token,
                               body={"versionNo": submitted["version_no"], **body})
        check(f"网页 {action} 不能处理已重送版本", status == 409, str(status))
    status, web_confirmed, _ = request("POST", web_path + "/confirm", token=reviewer_token,
                                      body={"versionNo": resubmitted["version_no"]})
    check("网页能确认并锁定手机送审的同一记录", status == 200
          and web_confirmed["record"]["id"] == complete_id
          and web_confirmed["record"]["status"] == "confirmed"
          and web_confirmed["measurements"][0]["rawDisplayValue"] == "200000.2", str(status))
    status, confirmed, _ = request("GET", path, token=token)
    check("手机已确认记录只显示结果", status == 200 and confirmed["review_actions"] == [], str(status))
    status, _, _ = request("PATCH", path + "/measurements", token=token,
                           body={**changes, "version_no": confirmed["version_no"]})
    check("手机不能修改已确认记录", status == 409, str(status))

    db = connect(DB_PATH)
    partial = verification_service.create_from_run(
        db, actor=actor, result={"balance_id": "DZTP170911C", "measurements": complete_measurements[:-1]},
        weight_set_id=weight_set_id, verified_on="2026-10-25",
        video_start_time="2026-10-25T11:10:00+08:00", allow_incomplete=True,
        operator_identity_status="unverified")
    db.close()
    partial_path = f"/api/v1/records/{partial['record']['id']}"
    status, draft, _ = request("GET", partial_path, token=token)
    check("缺测槽位及本人核验选项可见", status == 200
          and draft["measurements"][-1]["needs_review"]
          and draft["operator_verification_option"]["employeeNo"] == "JY101", str(status))
    status, _, _ = request("POST", partial_path + "/submit", token=token, body={"version_no": draft["version_no"]})
    check("人员未核验时拦截提交", status == 409, str(status))
    status, verified, _ = request("POST", partial_path + "/operator-verification", token=token,
        body={"version_no": draft["version_no"], "reason": "片头编号卡与本人工号一致",
              "operator_id": draft["operator_verification_option"]["id"]})
    check("手机核验本人并留痕", status == 200 and not verified["operator_verification_required"], str(status))
    status, filled, _ = request("PATCH", partial_path + "/measurements", token=token,
        body={"version_no": verified["version_no"], "reason": "按视频补录缺测",
              "measurements": [{"seq": draft["measurements"][-1]["measurement_seq"],
                                "rawDisplayValue": "10.0000", "rawDisplayUnit": "g", "videoOffsetSec": 120}]})
    check("从手机补齐缺测槽位并推导测量时间", status == 200
          and filled["measurements"][-1]["raw_value"] == "10.0000"
          and not filled["measurements"][-1]["needs_review"]
          and filled["measurements"][-1]["measurement_time"] is not None, str(status))

    status, payload, _ = request("GET", "/api/health")
    check("鏃?/api/health 浠嶅彲鐢?", status == 200, f"status={status}")

    section("鈶?閫€鍑虹櫥褰?")
    status, payload, _ = request("POST", "/api/v1/auth/logout", token=token)
    check("POST /auth/logout 鈫?200", status == 200, f"status={status}")
    status, payload, _ = request("GET", "/api/v1/auth/me", token=token)
    check("閫€鍑哄悗 Token 澶辨晥 鈫?401", status == 401, f"status={status}")

finally:
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    if logfile is not None:
        logfile.close()

log_path = TEMP / "server.log"
if log_path.is_file():
    text = log_path.read_text(encoding="utf-8", errors="replace")
    section("鈶?鏈嶅姟绔棩蹇楁棤寮傚父")
    check("鏃ュ織閲屾病鏈?Traceback", "Traceback" not in text,
          text[-300:] if "Traceback" in text else "")

shutil.rmtree(TEMP, ignore_errors=True)

print("\n" + "=" * 76)
print(f"閫氳繃 {passed} 椤癸紝澶辫触 {failed} 椤?")
print("=" * 76)
raise SystemExit(1 if failed else 0)

