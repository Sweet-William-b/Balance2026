"""选中后及识别期间的视频预览：鉴权、Range、任务持久化。"""
import json
import socket
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import Mock, patch

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
from db import bootstrap, connect, set_db, new_id, now_iso
from db.seed_demo import seed_database
from models import tasks, verification
from services import video_preview
from server import Handler, ThreadingHTTPServer


class PreviewHandler(Handler):
    def finish(self):
        try:
            super().finish()
        finally:
            from db import get_db
            get_db().close()


class PreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        (APP / ".cache").mkdir(exist_ok=True)
        cls.tmp = tempfile.TemporaryDirectory(prefix="video-preview-", dir=APP / ".cache")
        cls.db = connect(Path(cls.tmp.name) / "balance.db")
        bootstrap(cls.db); seed_database(cls.db); set_db(cls.db)
        cls.video = Path(cls.tmp.name) / "selected.mp4"
        cls.content = bytes(range(256)) * 16
        cls.video.write_bytes(cls.content)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), PreviewHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True); cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        cls.cookies = {}
        for name in ("operator", "operator2", "reviewer", "admin"):
            status, raw, _ = cls.call("POST", "/api/login", body={"loginName": name, "password": "Balance2026"})
            assert status == 200
            cls.cookies[name] = "balance_session=" + json.loads(raw)["token"]
        cls.owner = cls.db.query_one("SELECT * FROM user_account WHERE login_name='operator'")

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close(); cls.thread.join(timeout=3)
        cls.db.close_all(); set_db(None); cls.tmp.cleanup()

    @classmethod
    def call(cls, method, path, *, body=None, user=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(cls.base + path, data=data, method=method,
            headers={"Content-Type": "application/json", **(headers or {})})
        if user: request.add_header("Cookie", cls.cookies[user])
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, response.read(), dict(response.headers)
        except urllib.error.HTTPError as response:
            return response.code, response.read(), dict(response.headers)

    def selected_url(self):
        info = {"ok": True, "path": str(self.video), "name": self.video.name,
                "size_bytes": len(self.content), "duration": 10}
        with patch("picker.choose_video", return_value=str(self.video)), patch("picker.describe", return_value=info):
            status, raw, _ = self.call("GET", "/api/pick", user="operator")
        self.assertEqual(status, 200)
        return json.loads(raw)["preview_url"]

    def test_same_host_request_classification(self):
        for peer, local, expected in [
            ("127.0.0.1", "127.0.0.1", True),
            ("192.168.5.7", "192.168.5.7", True),
            ("192.168.5.13", "192.168.5.7", False),
        ]:
            with self.subTest(peer=peer):
                handler = object.__new__(Handler)
                handler.client_address = (peer, 12345)
                handler.connection = Mock()
                handler.connection.getsockname.return_value = (local, 8770)
                handler.path = "/api/v1/tasks/local"
                handler.headers = {"Host": "127.0.0.1", "X-Forwarded-For": "127.0.0.1"}
                request = handler.build_request("POST")
                self.assertEqual(request.is_same_host, expected)
                self.assertEqual(request.is_local, peer == "127.0.0.1")

    def test_local_task_through_own_lan_address(self):
        addresses = [entry[4][0] for entry in socket.getaddrinfo(
            socket.gethostname(), None, socket.AF_INET, socket.SOCK_STREAM)
            if not entry[4][0].startswith("127.")]
        if not addresses:
            self.skipTest("没有可用的本机局域网 IPv4 地址")
        address = addresses[0]
        server = ThreadingHTTPServer((address, 0), PreviewHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        body = {
            "client_request_id": new_id(), "video_path": str(self.video),
            "balance_id": self.db.scalar("SELECT id FROM balance LIMIT 1"),
            "weight_set_id": self.db.scalar("SELECT id FROM weight_set LIMIT 1"),
            "department": "同机局域网回归", "video_start_time": None,
        }
        url = f"http://{address}:{server.server_port}"
        headers = {"Content-Type": "application/json", "Cookie": self.cookies["operator"]}
        try:
            request = urllib.request.Request(url + "/api/v1/tasks/local",
                data=json.dumps(body).encode(), headers=headers, method="POST")
            with patch("services.tasks._probe_video", return_value={"duration": 10}):
                with opener.open(request, timeout=5) as response:
                    self.assertEqual(response.status, 201)
                    task = json.load(response)
                    self.assertEqual(task["status"], "queued")
            with opener.open(url + "/api/setup/status", timeout=5) as response:
                self.assertFalse(json.load(response)["allowedFromHere"])
            with patch.object(Handler, "client_ip", return_value="192.0.2.13"):
                with self.assertRaises(urllib.error.HTTPError) as raised:
                    opener.open(request, timeout=5)
                self.assertEqual(raised.exception.code, 422)
                self.assertIn("本地文件任务只能在本机创建",
                              raised.exception.read().decode("utf-8"))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_selected_video_range_and_head(self):
        url = self.selected_url()
        status, data, headers = self.call("GET", url, user="operator", headers={"Range": "bytes=128-143"})
        self.assertEqual(status, 206); self.assertEqual(data, self.content[128:144])
        self.assertEqual(headers["Content-Range"], f"bytes 128-143/{len(self.content)}")
        status, data, headers = self.call("HEAD", url, user="operator")
        self.assertEqual(status, 200); self.assertEqual(data, b"")
        self.assertEqual(int(headers["Content-Length"]), len(self.content))
        self.assertEqual(self.call("GET", url, user="operator", headers={"Range": "bytes=99999-"})[0], 416)

    def test_selected_video_permissions_and_expiry(self):
        url = self.selected_url()
        self.assertEqual(self.call("GET", url)[0], 401)
        for user in ("operator2", "reviewer", "admin"):
            self.assertEqual(self.call("GET", url, user=user)[0], 403)
        self.assertEqual(self.call("GET", "/api/video-previews/unissued/video?path=secret.txt", user="operator")[0], 404)
        with patch("services.video_preview.time.monotonic", return_value=float("inf")):
            self.assertEqual(self.call("GET", url, user="operator")[0], 404)

    def test_chinese_filename_stream(self):
        target = Path(self.tmp.name) / "检验视频.mp4"
        target.write_bytes(self.content)
        url = video_preview.register(self.owner, target)
        status, data, headers = self.call("GET", url, user="operator")
        self.assertEqual(status, 200); self.assertEqual(data, self.content)
        self.assertIn("filename*=UTF-8''", headers["Content-Disposition"])

    def test_task_video_before_record_and_after_grant_reset(self):
        target = Path(self.tmp.name) / "files/videos/task.mp4"
        target.parent.mkdir(parents=True, exist_ok=True); target.write_bytes(self.content)
        file_id = verification.insert_file(self.db, file_id=new_id(), kind="video", abs_path=str(target),
            rel_path="files/videos/task.mp4", size_bytes=len(self.content), mime="video/mp4")
        task_id = tasks.insert(self.db, task_id=new_id(), client_request_id=new_id(), user_id=self.owner["id"],
            source="web", balance_id=self.db.scalar("SELECT id FROM balance LIMIT 1"),
            weight_set_id=self.db.scalar("SELECT id FROM weight_set LIMIT 1"), department="预览测试",
            video_file_id=file_id, video_start_time="2026-11-10T10:00:00+08:00", created_at=now_iso())
        url = f"/api/tasks/{task_id}/video"
        video_preview._grants.clear()
        for status in ("queued", "processing", "completed", "failed"):
            self.db.execute("UPDATE recognition_task SET status=? WHERE id=?", (status, task_id))
            code, data, _ = self.call("GET", url, user="operator", headers={"Range": "bytes=-32"})
            self.assertEqual(code, 206); self.assertEqual(data, self.content[-32:])
        self.assertEqual(self.call("GET", url, user="operator2")[0], 403)
        self.assertEqual(self.call("GET", url)[0], 401)
        target.unlink()
        self.assertEqual(self.call("GET", url, user="operator")[0], 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
