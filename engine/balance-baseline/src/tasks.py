"""One local worker, persistent per-task files, and an isolated CLI process."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
TASK_ID = re.compile(r"[0-9a-f]{32}")
ARTIFACTS = ("result.json", "timeline.csv", "time_origin.json", "events.json", "stable_segments.json",
             "metrics.json", "asr_segments.json", "identity_candidates.json", "config.json",
             "visual_candidates.json", "measurement_plan.json")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def missing_fields(result):
    required = {"balance_id", "operator_id", "measurements", "warnings", "time_origin"}
    if not isinstance(result, dict) or not required <= result.keys():
        raise ValueError("Worker result does not match the result contract")
    if not isinstance(result["measurements"], list) or not isinstance(result["warnings"], list):
        raise ValueError("Invalid measurements/warnings in worker result")
    missing = [name for name in ("balance_id", "operator_id") if not result[name]]
    if not result["measurements"]:
        missing.append("measurements")
    if result["time_origin"].get("status") != "resolved":
        missing.append("time_origin")
    for i, measurement in enumerate(result["measurements"]):
        if measurement.get("status") != "matched" or measurement.get("measured_value") is None:
            missing.append(f"measurements[{i}].measured_value")
        if measurement.get("measurement_datetime") is None:
            missing.append(f"measurements[{i}].measurement_datetime")
    return missing


class TaskManager:
    def __init__(self, jobs_dir=ROOT / "outputs/tasks", worker_python=sys.executable,
                 cuda_python=None, config=ROOT / "config/default.yaml", input_roots=None,
                 timeout_seconds=3600, max_upload_bytes=1024**3, max_seconds=None):
        self.root = Path(jobs_dir).resolve()
        self.python = Path(worker_python).absolute()
        self.cuda_python = Path(cuda_python).absolute() if cuda_python else self.python
        self.config = Path(config).resolve()
        self.input_roots = [Path(p).resolve() for p in (input_roots or [ROOT.parent / "test_case"])]
        self.timeout = timeout_seconds
        self.max_bytes = max_upload_bytes
        self.max_seconds = max_seconds
        if timeout_seconds <= 0 or max_upload_bytes <= 0 or (max_seconds is not None and max_seconds <= 0):
            raise ValueError("Timeout, upload limit and max_seconds must be positive")
        if not self.python.is_file() or not self.cuda_python.is_file() or not self.config.is_file():
            raise ValueError("Worker Python or config file not found")
        self.root.mkdir(parents=True, exist_ok=True)
        # One manager owns this directory; another process must not fail its live tasks on startup.
        self.lock_file = (self.root / ".service.lock").open("a+b")
        self.lock_file.seek(0, 2)
        if self.lock_file.tell() == 0:
            self.lock_file.write(b"0"); self.lock_file.flush()
        self.lock_file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.lock_file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.lock_file.close()
            raise RuntimeError("Task directory is already owned by another service") from None
        for path in self.root.glob("*/task.json"):
            if TASK_ID.fullmatch(path.parent.name):
                task = json.loads(path.read_text(encoding="utf-8"))
                if task["status"] in ("queued", "running"):
                    task.update(status="failed", finished_at=now(),
                                error={"code": "SERVICE_RESTARTED", "message": "Service stopped before task completion"})
                    self._save(task)
        # ponytail: one worker avoids simultaneous model memory spikes; scale after measuring load.
        self.executor = ThreadPoolExecutor(max_workers=1)

    def _save(self, task):
        path = self.root / task["task_id"] / "task.json"
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(task, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        temp.replace(path)

    def get(self, task_id):
        if not isinstance(task_id, str) or not TASK_ID.fullmatch(task_id):
            raise KeyError("Task not found")
        path = self.root / task_id / "task.json"
        if not path.is_file():
            raise KeyError("Task not found")
        return json.loads(path.read_text(encoding="utf-8"))

    def submit(self, video_path, device="cpu"):
        video = Path(video_path).resolve()
        if not any(video.is_relative_to(root) for root in self.input_roots):
            raise PermissionError("Video path is outside configured input roots")
        if not video.is_file() or video.suffix.lower() != ".mp4":
            raise ValueError("Input must be an existing MP4 file")
        with video.open("rb") as stream:
            return self.submit_stream(stream, video.stat().st_size, device, video.name)

    def submit_stream(self, stream, length, device="cpu", filename="upload.mp4"):
        if device not in ("cpu", "cuda"):
            raise ValueError("Device must be cpu or cuda")
        if not isinstance(length, int) or not 0 < length <= self.max_bytes:
            raise ValueError("Empty input or video exceeds upload limit")
        task_id = uuid4().hex
        folder = self.root / task_id
        folder.mkdir()
        (folder / "output").mkdir()
        task = dict(schema_version="1.0", task_id=task_id, status="queued", recognition_state=None,
                    device=device, input_filename=Path(filename).name, created_at=now(), started_at=None,
                    finished_at=None, error=None, missing_fields=[], warnings=[], max_seconds=self.max_seconds)
        self._save(task)
        try:
            with (folder / "input.mp4").open("wb") as destination:
                remaining = length
                while remaining:
                    data = stream.read(min(1024**2, remaining))
                    if not data:
                        raise ValueError("Upload ended before Content-Length bytes were received")
                    destination.write(data)
                    remaining -= len(data)
            (folder / "config.yaml").write_bytes(self.config.read_bytes())
            self.executor.submit(self._run, task_id)
        except Exception as exc:
            task.update(status="failed", finished_at=now(), error={"code": "SUBMISSION_FAILED", "message": str(exc)})
            self._save(task)
            raise
        return task

    def _run(self, task_id):
        task = self.get(task_id)
        folder = self.root / task_id
        task.update(status="running", started_at=now())
        self._save(task)
        python = self.cuda_python if task["device"] == "cuda" else self.python
        command = [str(python), str(ROOT / "main.py"), "--video", str(folder / "input.mp4"),
                   "--output", str(folder / "output"), "--device", task["device"],
                   "--config", str(folder / "config.yaml")]
        if self.max_seconds is not None:
            command += ["--max-seconds", str(self.max_seconds)]
        env = os.environ.copy()
        env["PATH"] = str(python.parent) + os.pathsep + env.get("PATH", "")
        env["PYTHONUNBUFFERED"] = "1"
        try:
            with (folder / "worker.log").open("w", encoding="utf-8") as log:
                process_options = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
                with subprocess.Popen(command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                                      **process_options) as process:
                    try:
                        exit_code = process.wait(timeout=self.timeout)
                    except subprocess.TimeoutExpired:
                        # Include the ASR child in termination, not just the parent interpreter.
                        if os.name == "nt":
                            try:
                                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True,
                                               creationflags=subprocess.CREATE_NO_WINDOW, timeout=10)
                            except (OSError, subprocess.TimeoutExpired):
                                pass
                            finally:
                                if process.poll() is None:
                                    process.kill()
                        else:
                            os.killpg(process.pid, signal.SIGKILL)
                        process.wait()
                        task["error"] = {"code": "TIMEOUT", "message": "Recognition exceeded configured timeout"}
                        exit_code = process.returncode
            if task["error"] is None and exit_code != 0:
                task["error"] = {"code": "WORKER_FAILED", "message": "Recognition process failed; see worker.log",
                                 "exit_code": exit_code}
            if task["error"] is None:
                result = json.loads((folder / "output/result.json").read_text(encoding="utf-8"))
                task["missing_fields"] = missing_fields(result)
                task.update(recognition_state="partial" if task["missing_fields"] else "complete",
                            warnings=result["warnings"])
        except Exception as exc:
            task["error"] = {"code": "RESULT_OR_WORKER_ERROR", "message": str(exc)}
        task.update(status="failed" if task["error"] else "succeeded", finished_at=now())
        self._save(task)

    def result(self, task_id):
        task = self.get(task_id)
        if task["status"] != "succeeded":
            return {**task, "result": None}
        path = self.root / task_id / "output/result.json"
        return {**task, "result": json.loads(path.read_text(encoding="utf-8"))}

    def artifact(self, task_id, name):
        task = self.get(task_id)
        if name == "worker.log":
            path = self.root / task_id / name
        elif name in ARTIFACTS and task["status"] == "succeeded":
            path = self.root / task_id / "output" / name
        else:
            raise KeyError("Artifact not available")
        if not path.is_file():
            raise KeyError("Artifact not available")
        return path

    def close(self):
        self.executor.shutdown(wait=True)
        self.lock_file.close()
