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
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from db import bootstrap, connect                          # noqa: E402
from services import files as files_service                # noqa: E402
from models import verification as vmodel
from db import now_iso

TEMP = APP / ".cache" / "mediatest"
DB_PATH = TEMP / "balance.db"
PORT = 8803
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


def call(method: str, path: str, *, body=None, cookie=None, headers=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if cookie:
        req.add_header("Cookie", cookie)
    for name, value in (headers or {}).items():
        req.add_header(name, value)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read()
            return resp.status, raw, dict(resp.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), dict(exc.headers)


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


try:
    if TEMP.exists():
        shutil.rmtree(TEMP)
    TEMP.mkdir(parents=True)

    env = dict(os.environ)
    env["BALANCE_DATA_DIR"] = str(TEMP)
    env["BALANCE_TASK_WORKER"] = "0"
    env["PYTHONIOENCODING"] = "utf-8"
    seed = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "db.seed_demo", "--with-records"],
        cwd=str(APP), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace")
    if seed.returncode != 0:
        print(seed.stdout, seed.stderr)
        raise SystemExit(1)

    db = connect(DB_PATH)
    bootstrap(db)
    record = db.query_one(
        "SELECT v.*, u.login_name AS owner_login FROM verification v "
        "JOIN user_account u ON u.id = v.operator_id "
        "WHERE v.status='confirmed' ORDER BY v.record_no DESC LIMIT 1")
    if record is None:
        raise SystemExit("娌℃湁鍙敤浜庡獟浣撴祴璇曠殑璁板綍")
    owner_login = record["owner_login"]
    # 打印夹具显式填写必填条件；缺失时拒绝导出由验收专项测试覆盖。
    vmodel.upsert_extra(db, record["id"], cleanliness="ok", level_status="ok",
                       inner_calib_result="pass", outer_calib_result="pass",
                       abnormal_note="媒体回归合成样例，异常已登记", at=now_iso(), by=record["operator_id"])
    other_login = "lier" if owner_login == "liyi" else "liyi"

    media_dir = TEMP / "files" / "videos"
    media_dir.mkdir(parents=True)
    media_path = media_dir / "test-video.mp4"
    media_path.write_bytes(bytes(range(256)) * 16)   # 4096 bytes
    db.execute(
        "INSERT INTO file_object (id, kind, abs_path, rel_path, size_bytes, mime, "
        "verification_id, created_at, notes) "
        "VALUES (?, 'video', ?, ?, ?, ?, ?, ?, ?)",
        ("media-test-file", str(media_path),
         "files/videos/test-video.mp4", media_path.stat().st_size,
         "video/mp4", record["id"], "2026-10-24T00:00:00.000+08:00", "濯掍綋娴嬭瘯"))

    source = TEMP / "source.mov"
    source.write_bytes(b"mov-test")
    archived = files_service.archive_video(db, source)
    check("缃戦〉鏈湴瑙嗛褰掓。鍒板彈鎺х洰褰?",
          Path(archived["abs_path"]).is_file()
          and archived["rel_path"].startswith("files/videos/"),
          archived["rel_path"])
    check("MOV 浣跨敤 video/quicktime",
          archived["mime"] == "video/quicktime", archived["mime"])
    db.close()

    logfile = open(TEMP / "server.log", "wb")
    proc = subprocess.Popen(
        [sys.executable, "-X", "utf8", "server.py", "--port", str(PORT)],
        cwd=str(APP), env=env, stdout=logfile, stderr=subprocess.STDOUT)
    check("鏈嶅姟宸插惎鍔?", wait_for_server(), f"绔彛 {PORT}")

    section("鈶?鐧诲綍涓庤鎯?")
    status, raw, headers = call(
        "POST", "/api/login", body={"loginName": "qiyi", "password": "Balance2026"})
    cookie = (headers.get("Set-Cookie") or "").split(";")[0]
    check("澶嶆牳浜哄憳鐧诲綍", status == 200 and cookie.startswith("balance_session="),
          f"status={status}")

    status, raw, _ = call("GET", f"/api/records/{record['id']}", cookie=cookie)
    payload = json.loads(raw)
    check("璇︽儏 鈫?200", status == 200, f"status={status}")
    video = payload.get("record", {}).get("video") or {}
    check("璇︽儏甯?video.url", bool(video.get("url")), str(video))
    check("璇︽儏涓嶈繑鍥炵粷瀵硅矾寰?", "path" not in video, str(video))
    check("video.url 鎸囧悜璁板綍鎺ュ彛",
          video.get("url") == f"/api/records/{record['id']}/video",
          str(video.get("url")))

    section("鈶?b 鍗曟棩璁板綍鎵撳嵃椤?")
    status, raw, _ = call("GET", f"/print/records/{record['id']}", cookie=cookie)
    html = raw.decode("utf-8", "replace")
    check("澶嶆牳浜哄憳鎵撳紑宸茬‘璁よ褰曟墦鍗伴〉 鈫?200", status == 200, f"status={status}")
    check("  是独立打印页", "电子天平日常校验记录表" in html
          and "window.print()" in html)
    check("  没有颜色图例说明", "填写说明" not in html and "图例" not in html)
    order = [
        "科 室", "天平唯一号", "内部校正方式", "校验日期", "清洁",
        "砝码唯一号", "砝码标称质量值(L1)", "测量示值(I1-1)",
        "外部校正是否通过", "校验人员签名", "复核确认人签名",
    ]
    positions = [html.find(label) for label in order]
    check("  瀛楁椤哄簭涓庢ā鏉夸竴鑷?",
          all(pos >= 0 for pos in positions)
          and positions == sorted(positions), str(positions))
    check("  涓嶆樉绀鸿褰曠紪鍙?鐘舵€?鐗堟湰",
          "璁板綍缂栧彿" not in html and "鐘舵€?" not in html and "鐗堟湰" not in html)

    status, _, headers = call(
        "POST", "/api/login", body={"loginName": other_login, "password": "Balance2026"})
    other_cookie = (headers.get("Set-Cookie") or "").split(";")[0]
    status, _, _ = call(
        "GET", f"/print/records/{record['id']}", cookie=other_cookie)
    check("闈炲鏍镐汉鍛樹笉鑳芥墦寮€鎵撳嵃椤?鈫?403", status == 403, f"status={status}")

    status, _, headers = call(
        "POST", "/api/login", body={"loginName": "admin", "password": "Balance2026"})
    admin_cookie = (headers.get("Set-Cookie") or "").split(";")[0]
    status, _, _ = call(
        "GET", f"/print/records/{record['id']}", cookie=admin_cookie)
    check("绠＄悊鍛樹笉鑳芥墦寮€鎵撳嵃椤?鈫?403", status == 403, f"status={status}")

    section("鈶?瀹屾暣鎾斁 / HEAD / Range")
    status, raw, headers = call(
        "GET", f"/api/records/{record['id']}/video", cookie=cookie)
    check("瀹屾暣瑙嗛 鈫?200", status == 200, f"status={status}")
    check("  杩斿洖 4096 瀛楄妭", len(raw) == 4096, str(len(raw)))
    check("  Content-Type 涓?mp4",
          headers.get("Content-Type", "").startswith("video/mp4"),
          headers.get("Content-Type"))
    check("  甯?Accept-Ranges", headers.get("Accept-Ranges") == "bytes")

    status, raw, headers = call(
        "GET", f"/api/records/{record['id']}/video", cookie=cookie,
        headers={"Range": "bytes=0-99"})
    check("Range 0-99 鈫?206", status == 206, f"status={status}")
    check("  杩斿洖 100 瀛楄妭", len(raw) == 100, str(len(raw)))
    check("  Content-Range 姝ｇ‘",
          headers.get("Content-Range") == "bytes 0-99/4096",
          headers.get("Content-Range"))

    status, raw, headers = call(
        "HEAD", f"/api/records/{record['id']}/video", cookie=cookie)
    check("HEAD 鈫?200", status == 200, f"status={status}")
    check("  HEAD 鏃?body", raw == b"", str(len(raw)))
    check("  HEAD 甯?Content-Length",
          headers.get("Content-Length") == "4096",
          headers.get("Content-Length"))

    status, _, headers = call(
        "GET", f"/api/records/{record['id']}/video", cookie=cookie,
        headers={"Range": "bytes=999999-"})
    check("瓒婄晫 Range 鈫?416", status == 416, f"status={status}")
    check("  416 甯?Content-Range",
          headers.get("Content-Range") == "bytes */4096",
          headers.get("Content-Range"))

    status, _, headers = call(
        "GET", f"/api/records/{record['id']}/video?download=1", cookie=cookie)
    check("涓嬭浇妯″紡 鈫?attachment",
          headers.get("Content-Disposition", "").startswith("attachment"),
          headers.get("Content-Disposition"))

    section("鈶?鏉冮檺涓庣己澶辨枃浠?")
    status, _, _ = call("GET", f"/api/records/{record['id']}/video")
    check("鏈櫥褰?鈫?401", status == 401, f"status={status}")

    status, _, headers = call(
        "POST", "/api/login", body={"loginName": "admin", "password": "Balance2026"})
    admin_cookie = (headers.get("Set-Cookie") or "").split(";")[0]
    status, _, _ = call(
        "GET", f"/api/records/{record['id']}/video", cookie=admin_cookie)
    check("绠＄悊鍛?鈫?403", status == 403, f"status={status}")

    status, _, headers = call(
        "POST", "/api/login", body={"loginName": owner_login, "password": "Balance2026"})
    liyi_cookie = (headers.get("Set-Cookie") or "").split(";")[0]
    status, _, _ = call(
        "GET", f"/api/records/{record['id']}/video", cookie=liyi_cookie)
    check("璁板綍鏈汉 鈫?200", status == 200, f"status={status}")

    status, _, headers = call(
        "POST", "/api/login", body={"loginName": other_login, "password": "Balance2026"})
    other_cookie = (headers.get("Set-Cookie") or "").split(";")[0]
    status, _, _ = call(
        "GET", f"/api/records/{record['id']}/video", cookie=other_cookie)
    check("鍏朵粬妫€娴嬩汉鍛樺彲鏌ョ湅鍏ㄩ儴璁板綍鐨勮棰?", status == 200, f"status={status}")

    media_path.unlink()
    status, _, _ = call(
        "GET", f"/api/records/{record['id']}/video", cookie=cookie)
    check("鏂囦欢鍒犻櫎 鈫?404", status == 404, f"status={status}")

    section("鈶?椤甸潰")
    status, raw, _ = call("GET", "/pages/review-common.js")
    text = raw.decode("utf-8")
    check("椤甸潰鑴氭湰鍚?video-player", "video-player" in text)
    check("页面脚本含定位按钮", "定位" in text)
    check("页面脚本含下载链接", "下载原视频" in text)

finally:
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    if logfile is not None:
        logfile.close()

if (TEMP / "server.log").is_file():
    text = (TEMP / "server.log").read_text(encoding="utf-8", errors="replace")
    check("鏈嶅姟绔棩蹇楁棤 Traceback", "Traceback" not in text,
          text[-300:] if "Traceback" in text else "")

shutil.rmtree(TEMP, ignore_errors=True)

print("\n" + "=" * 76)
print(f"閫氳繃 {passed} 椤癸紝澶辫触 {failed} 椤?")
print("=" * 76)
raise SystemExit(1 if failed else 0)

