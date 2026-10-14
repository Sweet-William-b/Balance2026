"""Internal HTTP adapter for the balance baseline; bind to loopback by default."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import signal
import sys
from urllib.parse import parse_qs, unquote, urlsplit

from src.tasks import ROOT, TaskManager


class Handler(BaseHTTPRequestHandler):
    def send_json(self, status, data):
        payload = json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def error(self, status, code, message):
        self.send_json(status, {"schema_version": "1.0", "error": {"code": code, "message": message}})

    def do_POST(self):
        url = urlsplit(self.path)
        if url.path != "/tasks":
            self.error(404, "NOT_FOUND", "Unknown endpoint")
            return
        try:
            if "Content-Length" not in self.headers:
                self.error(411, "LENGTH_REQUIRED", "Content-Length is required")
                return
            length = int(self.headers["Content-Length"])
            content_type = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
            limit = 16384 if content_type == "application/json" else self.server.manager.max_bytes
            if not 0 < length <= limit:
                self.error(413, "JSON_LIMIT" if content_type == "application/json" else "UPLOAD_LIMIT",
                           "Empty request or body exceeds configured limit")
                return
            self.connection.settimeout(60)
            if content_type == "application/json":
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
                if not isinstance(payload, dict) or not isinstance(payload.get("video_path"), str):
                    raise ValueError("JSON must contain a string video_path")
                if set(payload) - {"video_path", "device"}:
                    raise ValueError("Unknown task parameters")
                task = self.server.manager.submit(payload["video_path"], payload.get("device", "cpu"))
            elif content_type in ("video/mp4", "application/octet-stream"):
                query = parse_qs(url.query)
                if set(query) - {"device"}:
                    raise ValueError("Unknown upload parameters")
                task = self.server.manager.submit_stream(self.rfile, length, query.get("device", ["cpu"])[0],
                                                         self.headers.get("X-Filename", "upload.mp4"))
            else:
                self.error(415, "CONTENT_TYPE", "Use application/json, video/mp4 or application/octet-stream")
                return
            self.send_json(202, {**task, "status_url": f"/tasks/{task['task_id']}",
                                 "result_url": f"/tasks/{task['task_id']}/result"})
        except PermissionError as exc:
            self.error(403, "INPUT_ROOT", str(exc))
        except (ValueError, UnicodeError) as exc:
            self.error(400, "INVALID_REQUEST", str(exc))
        except TimeoutError:
            self.error(408, "UPLOAD_TIMEOUT", "Upload was idle for too long")
        except Exception as exc:
            self.log_error("Submission failed: %s", exc)
            self.error(500, "INTERNAL_ERROR", "Unable to submit task; see service log")

    def do_GET(self):
        parts = unquote(urlsplit(self.path).path).strip("/").split("/")
        try:
            if parts == ["health"]:
                self.send_json(200, {"schema_version": "1.0", "status": "ok"})
            elif len(parts) == 2 and parts[0] == "tasks":
                self.send_json(200, self.server.manager.get(parts[1]))
            elif len(parts) == 3 and parts[0] == "tasks" and parts[2] == "result":
                result = self.server.manager.result(parts[1])
                if result["status"] in ("queued", "running"):
                    result["error"] = {"code": "TASK_NOT_FINISHED", "message": "Poll the task status first"}
                self.send_json(200 if result["status"] == "succeeded" else 409, result)
            elif len(parts) == 4 and parts[0] == "tasks" and parts[2] == "artifacts":
                path = self.server.manager.artifact(parts[1], parts[3])
                with path.open("rb") as stream:
                    remaining = path.stat().st_size
                    self.send_response(200)
                    self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
                    self.send_header("Content-Length", str(remaining))
                    self.send_header("Content-Disposition", f'attachment; filename="{path.name}"')
                    self.end_headers()
                    while remaining:
                        data = stream.read(min(1024**2, remaining))
                        if not data:
                            break
                        self.wfile.write(data)
                        remaining -= len(data)
            else:
                self.error(404, "NOT_FOUND", "Unknown endpoint")
        except KeyError:
            self.error(404, "NOT_FOUND", "Task or artifact not found")
        except Exception as exc:
            self.log_error("Request failed: %s", exc)
            self.error(500, "INTERNAL_ERROR", "Unable to read task; see service log")


def make_server(manager, host="127.0.0.1", port=8765):
    server = ThreadingHTTPServer((host, port), Handler)
    server.manager = manager
    server.daemon_threads = False
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--jobs-dir", type=Path, default=ROOT / "outputs/tasks")
    parser.add_argument("--worker-python", type=Path, default=Path(sys.executable))
    parser.add_argument("--cuda-python", type=Path)
    parser.add_argument("--config", type=Path, default=ROOT / "config/default.yaml")
    parser.add_argument("--input-root", type=Path, action="append", help="Allowed server-side video directory; repeatable")
    parser.add_argument("--timeout-seconds", type=float, default=3600)
    parser.add_argument("--max-upload-mb", type=int, default=1024)
    parser.add_argument("--max-seconds", type=float, help="Development only: process just this video prefix")
    args = parser.parse_args()
    manager = TaskManager(args.jobs_dir, args.worker_python, args.cuda_python, args.config, args.input_root,
                          args.timeout_seconds, args.max_upload_mb * 1024**2, args.max_seconds)
    try:
        server = make_server(manager, args.host, args.port)
    except Exception:
        manager.close()
        raise
    def stop(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    print(f"Balance API listening on http://{args.host}:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        manager.close()


if __name__ == "__main__":
    main()
