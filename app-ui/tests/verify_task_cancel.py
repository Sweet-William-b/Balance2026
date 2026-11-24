"""任务中止回归，使用隔离库及可终止的合成子进程。"""
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
sys.path.insert(0, str(APP.parent / "recognition-api"))
from db import bootstrap, connect, new_id, now_iso
from db.seed_demo import seed_database
from models import tasks, verification
from services import tasks as service
from services.errors import ConflictError, ForbiddenError, NotFoundError
from api.request import Request
from api.v1.tasks_api import cancel
from recognition_api.recognizer import terminate


class CancellationTests(unittest.TestCase):
    def setUp(self):
        (APP / ".cache").mkdir(exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=APP / ".cache", prefix="cancel-")
        self.db = connect(Path(self.tmp.name) / "balance.db")
        bootstrap(self.db)
        seed_database(self.db)
        self.owner = self.db.query_one("SELECT * FROM user_account WHERE login_name='operator'")
        self.other = self.db.query_one("SELECT * FROM user_account WHERE login_name='operator2'")
        self.reviewer = self.db.query_one("SELECT * FROM user_account WHERE login_name='reviewer'")
        self.task_id = new_id()
        video = Path(self.tmp.name) / "test.mp4"
        video.write_bytes(b"synthetic fixture")
        file_id = verification.insert_file(self.db, file_id=new_id(), kind="video",
            abs_path=str(video), rel_path="test.mp4", size_bytes=video.stat().st_size, mime="video/mp4")
        tasks.insert(self.db, task_id=self.task_id, client_request_id=new_id(), user_id=self.owner["id"],
            source="web", balance_id=self.db.scalar("SELECT id FROM balance LIMIT 1"),
            weight_set_id=self.db.scalar("SELECT id FROM weight_set LIMIT 1"), department="合成测试",
            video_file_id=file_id, video_start_time="2026-11-23T10:00:00+08:00", created_at=now_iso())
        self.worker = None
        self.process = None

    def tearDown(self):
        if self.process is not None:
            terminate(self.process)
        if self.worker is not None:
            self.worker.join(timeout=10)
        service._active_processes.clear()
        self.db.close_all()
        self.tmp.cleanup()

    def cancel(self, actor=None):
        return cancel(Request(db=self.db, method="POST", path=f"/api/v1/tasks/{self.task_id}/cancel",
            body={"_params": {"id": self.task_id}}, actor=actor or self.owner))

    def test_queued_cancel_is_idempotent_and_not_claimed(self):
        status, payload = self.cancel()
        self.assertEqual(status, 200)
        self.assertEqual(payload["error"]["code"], tasks.CANCELLED)
        self.assertIsNone(tasks.claim_next(self.db))
        self.assertEqual(self.cancel()[1]["error"]["code"], tasks.CANCELLED)

    def test_ownership_and_role_permissions(self):
        with self.assertRaises(NotFoundError):
            self.cancel(self.other)
        with self.assertRaises(ForbiddenError):
            self.cancel(self.reviewer)
        self.assertEqual(tasks.find(self.db, self.task_id)["status"], "queued")

    def test_completed_task_cannot_be_cancelled(self):
        tasks.mark_awaiting_time(self.db, self.task_id)
        with self.assertRaises(ConflictError):
            self.cancel()
        self.assertEqual(tasks.find(self.db, self.task_id)["status"], "completed")

    def test_process_termination_and_late_registration(self):
        for late in (False, True):
            with self.subTest(late=late):
                self.db.execute("UPDATE recognition_task SET status='queued', stage='queued', error_code=NULL WHERE id=?", (self.task_id,))
                task = tasks.claim_next(self.db)
                entered, release, registered = threading.Event(), threading.Event(), threading.Event()

                def recognize(**kwargs):
                    entered.set()
                    if late:
                        release.wait(10)
                    self.process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                                    start_new_session=sys.platform != "win32")
                    kwargs["on_process"](self.process)
                    registered.set()
                    self.process.wait(timeout=10)
                    raise RuntimeError("synthetic recognizer interrupted")

                recognizer = Mock()
                recognizer.recognize.side_effect = recognize
                with patch("picker.recognizer", return_value=recognizer), patch.object(service, "RUNS_DIR", Path(self.tmp.name) / "runs"), patch.object(service, "_save_result") as save:
                    def process_task():
                        try:
                            service._process(self.db, task)
                        finally:
                            self.db.close()
                    self.worker = threading.Thread(target=process_task)
                    self.worker.start()
                    self.assertTrue(entered.wait(5))
                    if not late:
                        self.assertTrue(registered.wait(5))
                    status, payload = self.cancel()
                    self.assertEqual(status, 202 if late else 200)
                    release.set()
                    self.worker.join(timeout=10)
                    self.assertFalse(self.worker.is_alive())
                    self.assertIsNotNone(self.process.poll())
                    save.assert_not_called()
                self.assertEqual(tasks.find(self.db, self.task_id)["error_code"], tasks.CANCELLED)
                self.assertNotIn(self.task_id, service._active_processes)

    def test_termination_can_be_retried_and_progress_does_not_override_request(self):
        tasks.claim_next(self.db)
        service._active_processes[self.task_id] = Mock()
        with patch("recognition_api.recognizer.terminate", side_effect=OSError("synthetic termination failure")):
            self.assertEqual(self.cancel()[0], 202)
        with patch("recognition_api.recognizer.terminate", return_value=False):
            status, payload = self.cancel()
        self.assertEqual(status, 202)
        self.assertTrue(payload["cancel_requested"])
        tasks.update_progress(self.db, self.task_id, stage="recognizing", progress_percent=25, message="old progress")
        self.assertEqual(tasks.find(self.db, self.task_id)["message"], "正在中止识别")
        with patch("recognition_api.recognizer.terminate", return_value=True):
            self.assertEqual(self.cancel()[0], 200)
        tasks.mark_failed(self.db, self.task_id, code="RECOGNITION_FAILED", message="late worker error")
        tasks.mark_awaiting_time(self.db, self.task_id)
        self.assertEqual(tasks.find(self.db, self.task_id)["error_code"], tasks.CANCELLED)
        self.assertEqual(tasks.find(self.db, self.task_id)["status"], "failed")


if __name__ == "__main__":
    unittest.main(verbosity=2)
