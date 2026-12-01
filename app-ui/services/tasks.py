"""识别任务：手机上传 / 网页本地文件共用的队列与工作线程。

★ 任务落库（recognition_task），服务重启后：
    - queued 继续排队
    - processing 标记为 failed（SERVICE_RESTARTED），不自动重试
★ 单工作线程：CPU 识别一次只能跑一个任务，避免模型内存翻倍。
★ 任务完成后自动生成 **草稿记录**；识别不齐也生成，缺失由 v1 详情补 null。
"""

from __future__ import annotations

import csv
import json
import logging
import re
import shutil
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from db import SQLiteDatabase, data_dir, new_id, now_iso
from models import accounts as accounts_model
from models import balance as balance_model
from models import tasks as tmodel
from models import weights as weights_model

from . import audit, files as files_service
from . import verification as verification_service
from .errors import (
    ConflictError,
    NotFoundError,
    ServiceError,
    UnsupportedMediaTypeError,
    ValidationError,
)

#: 与 /api/v1/upload-policy 保持一致
ALLOWED_EXTENSIONS = (".mp4", ".mov", ".m4v")
MAX_FILE_SIZE_BYTES = 2 * 1024 ** 3
MAX_DURATION_SECONDS = None

RUNS_DIR = Path(__file__).resolve().parent.parent / "runs"

STAGE_BY_ENGINE = {1: "preprocessing", 2: "preprocessing",
                   3: "recognizing", 4: "recognizing", 5: "evaluating"}


# --------------------------------------------------------------------------- #
# 校验
# --------------------------------------------------------------------------- #
def _check_extension(name: str) -> str:
    suffix = Path(name or "").suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise UnsupportedMediaTypeError(
            f"不支持该视频格式：{suffix or '（无扩展名）'}；"
            f"支持 {', '.join(ALLOWED_EXTENSIONS)}")
    return suffix


def _check_client_request_id(value: str) -> str:
    value = (value or "").strip()
    if not 8 <= len(value) <= 64:
        raise ValidationError("client_request_id 必须是 8~64 个字符")
    if not all(char.isalnum() or char in "-_" for char in value):
        raise ValidationError("client_request_id 只能包含字母、数字、- 和 _")
    return value


def _check_start_time(value: str) -> tuple[str, datetime]:
    raw = (value or "").strip()
    try:
        moment = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise ValidationError(
            "video_start_time 必须是带时区的 ISO 8601 时间") from exc
    if moment.tzinfo is None:
        raise ValidationError("video_start_time 必须带时区")
    return moment.isoformat(timespec="seconds"), moment


def _optional_start_time(value: str | None) -> str:
    """网页任务允许暂时没有时间，识别完成后再由检验人员补填。"""
    if value is None or not str(value).strip():
        return ""
    normalized, _ = _check_start_time(str(value))
    return normalized


def _check_reference(db: SQLiteDatabase, balance_id: str,
                     weight_set_id: str) -> tuple[dict, dict]:
    balance = balance_model.find_by_id(db, balance_id or "")
    if balance is None or balance["status"] != "active":
        raise ValidationError("选择的天平不存在或已停用")
    weight_set = weights_model.find_by_id(db, weight_set_id or "")
    if weight_set is None or weight_set["status"] != "active":
        raise ValidationError("选择的砝码套装不存在或已停用")
    items = weights_model.items_of(db, weight_set["id"])
    if len(items) < 3:
        raise ValidationError(
            f"砝码套装至少要有 3 个标称值，当前 {len(items)} 个")
    return balance, weight_set


def _check_department(value: str) -> str:
    text = (value or "").strip()
    if not text:
        raise ValidationError("科室不能为空")
    if len(text) > 64:
        raise ValidationError("科室最多 64 个字符")
    return text


def _collection_context(raw: str | None) -> str | None:
    if raw is None:
        return None
    allowed = ("equipment", "identity_card", "camera_frame")
    try:
        data = json.loads(raw)
        if not isinstance(data, dict) or set(data) != {"checks", "timePending"}:
            raise ValueError()
        checks = data["checks"]
        if (not isinstance(checks, dict) or (checks and set(checks) != set(allowed))
                or type(data["timePending"]) is not bool):
            raise ValueError()
        data["checks"] = {key: _check_start_time(checks[key])[0] for key in allowed if key in checks}
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValidationError("手机采集检查项或时间来源格式不正确") from exc
    return json.dumps(data, separators=(",", ":"))


# --------------------------------------------------------------------------- #
# 创建任务
# --------------------------------------------------------------------------- #
def _insert_file(db: SQLiteDatabase, *, path: Path, size: int,
                 notes: str) -> str:
    return _vmodel_insert_file(db, path=path, size=size, notes=notes)


def _vmodel_insert_file(db: SQLiteDatabase, *, path: Path, size: int,
                        notes: str) -> str:
    from models import verification as vmodel
    archived = files_service.archive_video(db, path)
    return vmodel.insert_file(
        db, file_id=new_id(), kind="video",
        abs_path=archived["abs_path"], rel_path=archived["rel_path"],
        size_bytes=archived["sizeBytes"], mime=archived["mime"], notes=notes)


def _expected_employee_no(actor: dict) -> str:
    if (actor or {}).get("role") != "operator":
        raise ValidationError("只有校验人员可以创建识别任务")
    employee_no = str((actor or {}).get("employee_no") or "").strip().upper()
    if not employee_no:
        raise ValidationError("当前校验人员未配置人员编号，请先由管理员配置")
    return employee_no


def _create_task_row(
    db: SQLiteDatabase,
    *,
    actor: dict,
    source: str,
    client_request_id: str,
    balance_id: str,
    weight_set_id: str,
    department: str,
    video_start_time: str,
    video_file_id: str,
    expected_employee_no: str,
    collection_context: str | None = None,
) -> tuple[dict, bool]:
    existing = tmodel.find_by_client(db, actor["id"], client_request_id)
    if existing is not None:
        same = (existing["balance_id"] == balance_id
                and existing["weight_set_id"] == weight_set_id
                and existing["department"] == department
                and existing["video_start_time"] == video_start_time
                and existing["source"] == source
                and existing.get("expected_employee_no") == expected_employee_no
                and existing.get("collection_context") == collection_context)
        if not same:
            raise ConflictError("client_request_id 已用于内容不同的任务")
        return existing, False

    task_id = new_id()
    with db.transaction():
        tmodel.insert(
            db, task_id=task_id, client_request_id=client_request_id,
            user_id=actor["id"], source=source, balance_id=balance_id,
            weight_set_id=weight_set_id, department=department,
            video_file_id=video_file_id, video_start_time=video_start_time,
            expected_employee_no=expected_employee_no,
            collection_context=collection_context,
            created_at=now_iso())
        audit.record(
            db, action="import", actor=actor, target_type="task",
            target_id=task_id,
            after={"source": source, "balance_id": balance_id,
                   "weight_set_id": weight_set_id,
                   "expected_employee_no": expected_employee_no,
                   "video_start_time": video_start_time},
            detail=f"创建识别任务（{source}）")
    return tmodel.find(db, task_id), True


def create_local_task(
    db: SQLiteDatabase,
    *,
    actor: dict,
    client_request_id: str,
    balance_id: str,
    weight_set_id: str,
    department: str,
    video_start_time: str | None,
    video_path: str,
) -> tuple[dict, bool]:
    """网页本地文件：不复制视频，直接登记路径后入队。"""
    actor = actor or {}
    if not actor.get("id"):
        raise ValidationError("请先登录")
    expected_employee_no = _expected_employee_no(actor)
    client_request_id = _check_client_request_id(client_request_id)
    video_start_time = _optional_start_time(video_start_time)
    department = _check_department(department)
    _check_reference(db, balance_id, weight_set_id)

    path = Path(video_path or "")
    if not path.is_file():
        raise ValidationError("视频文件不存在")
    _check_extension(path.name)
    _probe_video(path)

    existing = tmodel.find_by_client(db, actor["id"], client_request_id)
    if existing is not None:
        return _create_task_row(
            db, actor=actor, source="web",
            client_request_id=client_request_id,
            balance_id=balance_id, weight_set_id=weight_set_id,
            department=department, video_start_time=video_start_time,
            video_file_id=existing.get("video_file_id"),
            expected_employee_no=expected_employee_no)

    file_id = _insert_file(db, path=path, size=path.stat().st_size,
                           notes="网页本地文件")
    return _create_task_row(
        db, actor=actor, source="web", client_request_id=client_request_id,
        balance_id=balance_id, weight_set_id=weight_set_id,
        department=department, video_start_time=video_start_time,
        video_file_id=file_id, expected_employee_no=expected_employee_no)


def create_upload_task(
    db: SQLiteDatabase,
    *,
    actor: dict,
    client_request_id: str,
    balance_id: str,
    weight_set_id: str,
    department: str,
    video_start_time: str,
    temp_path: str | Path,
    original_name: str,
    size_bytes: int,
    collection_context: str | None = None,
) -> tuple[dict, bool]:
    """手机上传：校验并搬到 data/files/videos，再入队。"""
    actor = actor or {}
    if not actor.get("id"):
        raise ValidationError("请先登录")
    expected_employee_no = _expected_employee_no(actor)
    client_request_id = _check_client_request_id(client_request_id)
    video_start_time, _ = _check_start_time(video_start_time)
    collection_context = _collection_context(collection_context)
    department = _check_department(department)
    _check_reference(db, balance_id, weight_set_id)
    suffix = _check_extension(original_name)

    temp = Path(temp_path)
    if not temp.is_file():
        raise ValidationError("上传文件保存失败")
    if size_bytes <= 0:
        raise ValidationError("上传文件为空")
    if size_bytes > MAX_FILE_SIZE_BYTES:
        raise ValidationError("上传文件超过大小限制")

    # 幂等重试：只有请求内容完全一致才复用；字段或文件大小不同都算冲突。
    existing = tmodel.find_by_client(db, actor["id"], client_request_id)
    if existing is not None:
        same = (
            existing.get("video_size_bytes") is None
            or int(existing["video_size_bytes"]) == int(size_bytes)
        ) and (
            existing.get("balance_id") == balance_id
            and existing.get("weight_set_id") == weight_set_id
            and existing.get("department") == department
            and existing.get("video_start_time") == video_start_time
            and existing.get("source") == "mobile"
            and existing.get("expected_employee_no") == expected_employee_no
            and existing.get("collection_context") == collection_context
        )
        if not same:
            raise ConflictError("client_request_id 已用于内容不同的上传")
        temp.unlink(missing_ok=True)
        return existing, False

    try:
        _probe_video(temp)
    except UnsupportedMediaTypeError:
        temp.unlink(missing_ok=True)
        raise

    folder = data_dir() / "files" / "videos"
    folder.mkdir(parents=True, exist_ok=True)
    final = folder / f"{uuid.uuid4().hex}{suffix}"
    shutil.move(str(temp), str(final))

    keep_file = False
    try:
        with db.transaction():
            previous = tmodel.find_by_client(db, actor["id"], client_request_id)
            if previous and previous["video_size_bytes"] != size_bytes:
                raise ConflictError("client_request_id 已用于内容不同的上传")
            file_id = (previous["video_file_id"] if previous else
                       _insert_file(db, path=final, size=size_bytes, notes="手机上传视频"))
            task, created = _create_task_row(
                db, actor=actor, source="mobile", client_request_id=client_request_id,
                balance_id=balance_id, weight_set_id=weight_set_id,
                department=department, video_start_time=video_start_time,
                video_file_id=file_id, expected_employee_no=expected_employee_no,
                collection_context=collection_context)
        keep_file = created
        return task, created
    finally:
        if not keep_file:
            final.unlink(missing_ok=True)


def _probe_video(path: Path) -> dict:
    """用 ffprobe 校验真实内容，不信任扩展名。"""
    try:
        from picker import VideoError, probe_video
    except Exception as exc:                    # noqa: BLE001
        raise UnsupportedMediaTypeError(f"识别组件不可用：{exc}") from exc

    try:
        info = probe_video(path)
    except VideoError as exc:
        raise UnsupportedMediaTypeError(f"无法读取视频：{exc}") from exc
    duration = info.get("duration")
    if MAX_DURATION_SECONDS and duration and duration > MAX_DURATION_SECONDS:
        raise ValidationError("视频时长超过限制")
    return info


# --------------------------------------------------------------------------- #
# 视图与查询
# --------------------------------------------------------------------------- #
def _read_stream(task_id: str, *, limit: int = 300) -> list[dict]:
    """从引擎的逐采样帧 timeline.csv 读最近一批 OCR 读数。

    引擎每 1.3 秒 flush 一次，所以任务处理中也能看到；文件还没生成/正在重写时
    返回空列表，不影响任务本身。
    """
    path = RUNS_DIR / f"task_{task_id}" / "timeline.csv"
    if not path.is_file():
        return []
    rows: list[dict] = []
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            for item in csv.DictReader(handle):
                display = (item.get("display_value") or "").strip()
                raw = (item.get("corrected_ocr") or "").strip()
                if not display and not raw:
                    continue
                try:
                    stamp = float(item.get("timestamp") or 0)
                except (TypeError, ValueError):
                    continue
                rows.append({
                    "timestamp": stamp,
                    "displayValue": display or raw,
                    "unit": (item.get("unit") or "").strip(),
                    "raw": raw,
                    "stable": (item.get("stable") or "").lower() == "true",
                })
    except (OSError, csv.Error, UnicodeError):
        return []
    return rows[-max(1, limit):]


def _task_error_text(task: dict) -> str:
    code = task.get("error_code") or "RECOGNITION_FAILED"
    if code == tmodel.CANCELLED:
        return "识别任务已中止"
    detail = task.get("error_message") or ""
    if code == "OPERATOR_MISMATCH":
        marker = "[OPERATOR_MISMATCH]"
        for line in detail.splitlines():
            if marker in line:
                return line.split(marker, 1)[1].strip()
            if line.startswith("视频人员编号 "):
                return line
        return "视频人员编号与当前登录人员不一致，识别已中止"
    if code == "RECOGNITION_TIMEOUT":
        duration = re.match(r"识别超过 ([\d.]+) 秒", detail)
        if duration:
            return f"识别超过 {duration[1]} 秒，任务已停止，未生成记录。"
        return "识别超时，请检查视频文件后重试"
    if code == "VIDEO_NOT_FOUND":
        return "视频文件不存在或已丢失"
    if code == "RECORD_CREATE_FAILED":
        return detail.splitlines()[0] if detail else "识别完成，但记录生成失败"
    if code == "RECORD_READ_FAILED":
        return "识别完成，但读取记录失败"
    if code == "SERVICE_RESTARTED":
        return "服务重启导致任务中断，请重新提交"
    if code == "TASK_ERROR":
        return "任务处理异常，请检查视频和台账后重试"
    reason = detail.casefold()
    if "asr model missing" in reason:
        return "视频有音轨，但识别服务缺少本地语音模型，未生成记录。"
    if any(token in reason for token in ("moov atom not found", "invalid data found when processing input")):
        return "视频文件无法解码，可能尚未完整保存或已损坏，未生成记录。"
    if "ffprobe" in reason and "not found" in reason:
        return "识别服务缺少视频读取组件 FFprobe，未生成记录。"
    return "识别未完成，请检查视频和台账后重试"


def task_payload(task: dict | None, *, stream: list[dict] | None = None) -> dict | None:
    if task is None:
        return None
    error = None
    if task["status"] == "failed":
        error = {
            "code": task.get("error_code") or "RECOGNITION_FAILED",
            "message": _task_error_text(task),
            "retryable": False,
            "detail": task.get("error_message") or "",
        }
    payload = {
        "task_id": task["id"],
        "video_url": f"/api/tasks/{task['id']}/video",
        "status": task["status"],
        "stage": task["stage"],
        "progress_percent": (round(float(task["progress_percent"]), 1)
                             if task.get("progress_percent") is not None else None),
        "message": task.get("message"),
        "cancel_requested": task.get("error_code") == tmodel.CANCEL_REQUESTED,
        "record_id": task.get("record_id"),
        "video_start_time": task.get("video_start_time"),
        "needs_start_time": bool(
            task["status"] == "completed"
            and not task.get("record_id")
            and not task.get("video_start_time")),
        "error": error,
        "source": task.get("source"),
        "user_id": task.get("user_id"),
        "user_name": task.get("user_name"),
        "balance_id": task.get("balance_id"),
        "balance_serial": task.get("balance_serial"),
        "weight_set_no": task.get("weight_set_no"),
        "expected_employee_no": task.get("expected_employee_no"),
        "operator_identity_status": task.get("operator_identity_status"),
        "created_at": task["created_at"],
        "started_at": task.get("started_at"),
        "finished_at": task.get("finished_at"),
        "updated_at": task["updated_at"],
    }
    if stream is not None:
        payload["stream"] = stream
    return payload


def _can_view(actor: dict, task: dict) -> bool:
    role = (actor or {}).get("role", "")
    if role in ("reviewer", "admin"):
        return True
    return task.get("user_id") == (actor or {}).get("id")


def get_task(db: SQLiteDatabase, *, actor: dict, task_id: str) -> dict:
    task = tmodel.find(db, task_id or "")
    if task is None or not _can_view(actor or {}, task):
        raise NotFoundError("任务不存在")
    return task_payload(task, stream=_read_stream(task["id"]))


def finalize_task(db: SQLiteDatabase, *, actor: dict, task_id: str,
                  video_start_time: str) -> dict:
    """识别已完成但缺少拍摄时间时，补时间并生成记录。"""
    with db.transaction():
        task = tmodel.find(db, task_id or "")
        if task is None or task.get("user_id") != (actor or {}).get("id"):
            raise NotFoundError("任务不存在")
        if task["status"] != "completed" or task.get("record_id"):
            raise ConflictError("任务已经生成记录")
        if task.get("video_start_time"):
            raise ConflictError("任务已经有拍摄时间")
        normalized, _ = _check_start_time(video_start_time)
        result_path = RUNS_DIR / f"task_{task_id}" / "result.json"
        if not result_path.is_file():
            raise ConflictError("识别结果文件不存在，无法补生成记录")
        try:
            result_raw = json.loads(result_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ConflictError(f"识别结果文件读取失败：{exc}") from exc

        auto_identify = task["source"] == "web"
        record = verification_service.create_from_run(
            db,
            actor=actor,
            result=result_raw,
            balance_id=None if auto_identify else task["balance_id"],
            weight_set_id=None if auto_identify else task["weight_set_id"],
            department=None if auto_identify else task["department"],
            video_start_time=normalized,
            video_file_id=task["video_file_id"],
            allow_incomplete=True,
            task_id=task_id,
            source=task["source"],
            collection_context=json.loads(task.get("collection_context") or "{}"),
        )
        header = record["record"]
        tmodel.update_identity(
            db, task_id,
            balance_id=header["balance"]["id"],
            weight_set_id=header["weightSet"]["id"],
            operator_identity_status=header.get("operatorIdentityStatus"))
        tmodel.complete_with_time(
            db, task_id, video_start_time=normalized,
            record_id=header["id"])
        return record


def list_tasks(
    db: SQLiteDatabase,
    *,
    actor: dict,
    page: int = 1,
    page_size: int = 20,
    status: str | None = None,
) -> dict:
    page = max(1, int(page or 1))
    page_size = max(1, min(int(page_size or 20), 100))
    status = (status or "").strip() or None
    if status and status not in tmodel.STATUSES:
        raise ValidationError("status 取值不合法")

    user_id = None if (actor or {}).get("role") in ("reviewer", "admin") else actor.get("id")
    rows = tmodel.query(db, user_id=user_id, status=status,
                        limit=page_size, offset=(page - 1) * page_size)
    total = tmodel.count(db, user_id=user_id, status=status)
    return {
        "items": [task_payload(row) for row in rows],
        "page": page,
        "page_size": page_size,
        "total": total,
    }


# --------------------------------------------------------------------------- #
# 工作线程
# --------------------------------------------------------------------------- #
_task_control = threading.RLock()
_active_processes = {}
_worker: threading.Thread | None = None
_stop = threading.Event()


def start_worker(db: SQLiteDatabase) -> None:
    global _worker
    if _worker is not None and _worker.is_alive():
        return
    recovered = tmodel.recover_processing(db)
    if recovered:
        print(f"[task] 上次中断的任务已标记失败：{recovered} 个")
    _stop.clear()
    _worker = threading.Thread(target=_loop, args=(db,), name="task-worker",
                               daemon=True)
    _worker.start()
    print("[task] 识别任务队列已启动")


def stop_worker() -> None:
    _stop.set()
    if _worker is not None:
        _worker.join(timeout=3)


def _loop(db: SQLiteDatabase) -> None:
    while not _stop.is_set():
        try:
            with _task_control:
                task = tmodel.claim_next(db)
        except Exception as exc:                # noqa: BLE001
            print(f"[task] 取任务失败：{exc}")
            task = None
        if task is None:
            _stop.wait(1.0)
            continue
        try:
            _process(db, task)
        except Exception as exc:                # noqa: BLE001
            print(f"[task] 任务异常：{exc}")
            with _task_control:
                if not _finish_cancellation(db, task["id"]):
                    tmodel.mark_failed(db, task["id"], code="TASK_ERROR", message=str(exc)[:500])


def _progress_percent(event_stage: int | None,
                      video_percent: float | None,
                      previous: float | None) -> float:
    """把引擎的「画面百分比」换算成整条任务进度。

    画面 OCR 只占前 80%，语音识别阶段没有自己的百分比，停在 85；
    判定/保存 95/99；只有任务真正完成才由 mark_completed 写成 100。
    """
    if event_stage in (1, 2):
        return float(previous or 0.0)
    if event_stage == 3:
        if video_percent is None:
            return float(previous or 0.0)
        return max(float(previous or 0.0), min(80.0, video_percent * 0.8))
    if event_stage == 4:
        return max(float(previous or 0.0), 85.0)
    if event_stage == 5:
        return max(float(previous or 0.0), 95.0)
    return float(previous or 0.0)


def _finish_cancellation(db: SQLiteDatabase, task_id: str) -> bool:
    task = tmodel.find(db, task_id)
    if task and task.get("error_code") in (tmodel.CANCEL_REQUESTED, tmodel.CANCELLED):
        tmodel.mark_cancelled(db, task_id)
        return True
    return False


def _terminate_process(process) -> bool:
    from recognition_api.recognizer import terminate
    try:
        return terminate(process)
    except OSError as exc:
        print(f"[task] 中止进程失败，可重试：{exc}")
        return False


def cancel_task(db: SQLiteDatabase, *, actor: dict, task_id: str) -> dict:
    with _task_control:
        task = tmodel.find(db, task_id)
        if task is None or task["user_id"] != (actor or {}).get("id"):
            raise NotFoundError("任务不存在")
        if task.get("error_code") == tmodel.CANCELLED:
            return task_payload(task)
        if task["status"] not in ("queued", "processing") or task.get("record_id"):
            raise ConflictError("任务已经结束，无法中止")
        if task["status"] == "queued":
            tmodel.mark_cancelled(db, task_id)
            return task_payload(tmodel.find(db, task_id))
        tmodel.request_cancel(db, task_id)
        process = _active_processes.get(task_id)
    if process is not None:
        if _terminate_process(process):
            with _task_control:
                tmodel.mark_cancelled(db, task_id)
    return task_payload(tmodel.find(db, task_id))


def _process(db: SQLiteDatabase, task: dict) -> None:
    with _task_control:
        if _finish_cancellation(db, task["id"]):
            return
    try:
        _process_task(db, task)
    finally:
        with _task_control:
            _finish_cancellation(db, task["id"])
            _active_processes.pop(task["id"], None)


def _process_task(db: SQLiteDatabase, task: dict) -> None:
    task_id = task["id"]
    video_path = task.get("video_path")
    if not video_path or not Path(video_path).is_file():
        tmodel.mark_failed(db, task_id, code="VIDEO_NOT_FOUND",
                           message="上传的视频文件不存在")
        return

    actor = accounts_model.find_by_id(db, task["user_id"]) or {
        "id": task["user_id"], "login_name": None, "role": "operator"}
    output = RUNS_DIR / f"task_{task_id}"
    output.mkdir(parents=True, exist_ok=True)

    last = {"at": 0.0, "percent": 0.0, "stage": "preprocessing"}

    def on_progress(event) -> None:
        if event.stage is None:
            # 非阶段行（例如“开始处理”）只更新日志，不把进度打回 0。
            stage = last["stage"]
            percent = last["percent"]
        else:
            stage = STAGE_BY_ENGINE.get(event.stage, "recognizing")
            percent = _progress_percent(
                event.stage, event.video_percent, last["percent"])
        now = time.time()
        changed = (stage != last["stage"]
                   or (percent is not None
                       and (last["percent"] is None
                            or abs(percent - last["percent"]) >= 2)))
        if not changed and now - last["at"] < 2:
            return
        last.update(at=now, percent=percent, stage=stage)
        try:
            tmodel.update_progress(
                db, task_id, stage=stage, progress_percent=percent,
                message=(event.raw or "")[:200] or None)
        except Exception:                       # noqa: BLE001
            pass                                # 进度写库失败不影响识别

    tmodel.update_progress(db, task_id, stage="preprocessing",
                           progress_percent=0, message="开始处理")
    expected_employee_no = task.get("expected_employee_no")
    extra_args = (("--expected-operator", expected_employee_no,
                   "--identity-window", "30")
                  if expected_employee_no else ())

    def on_process(process) -> None:
        with _task_control:
            _active_processes[task_id] = process
            current = tmodel.find(db, task_id)
            cancelling = current.get("error_code") == tmodel.CANCEL_REQUESTED
        if cancelling:
            if _terminate_process(process):
                with _task_control:
                    tmodel.mark_cancelled(db, task_id)

    try:
        from picker import recognizer
        result = recognizer().recognize(
            video=video_path, output=output, on_progress=on_progress,
            on_process=on_process, extra_args=extra_args)
    except Exception as exc:                    # noqa: BLE001
        text = str(exc)
        if "OPERATOR_MISMATCH" in text:
            code = "OPERATOR_MISMATCH"
            text = _task_error_text({"error_code": code, "error_message": text})
        elif text.startswith("识别超过 ") or "超时" in text:
            code = "RECOGNITION_TIMEOUT"
        else:
            code = "RECOGNITION_FAILED"
        with _task_control:
            if not _finish_cancellation(db, task_id):
                tmodel.mark_failed(db, task_id, code=code, message=text[:500])
        return

    with _task_control:
        if _finish_cancellation(db, task_id):
            return
        _save_result(db, task, result, actor)


def _save_result(db: SQLiteDatabase, task: dict, result, actor: dict) -> None:
    task_id = task["id"]
    # 网页任务没有自动识别到拍摄时间：先保留识别结果，等检验人员补时间后再生成记录。
    if not task.get("video_start_time"):
        tmodel.mark_awaiting_time(db, task_id)
        return

    # 网页本地任务不再让检验人员选天平/套装：用视频识别结果解析。
    # 手机任务仍使用提交时明确选择的台账。
    auto_identify = task["source"] == "web"
    balance_id = None if auto_identify else task["balance_id"]
    weight_set_id = None if auto_identify else task["weight_set_id"]
    department = None if auto_identify else task["department"]

    tmodel.update_progress(db, task_id, stage="saving", progress_percent=99,
                           message="保存记录")
    try:
        record = verification_service.create_from_run(
            db,
            actor=actor,
            result=result.raw,
            balance_id=balance_id,
            weight_set_id=weight_set_id,
            department=department,
            video_start_time=task["video_start_time"],
            video_file_id=task["video_file_id"],
            allow_incomplete=True,
            task_id=task_id,
            source=task["source"],
            collection_context=json.loads(task.get("collection_context") or "{}"),
        )
    except ServiceError as exc:
        tmodel.mark_failed(db, task_id, code="RECORD_CREATE_FAILED", message=exc.message[:500])
        return
    except Exception:                           # noqa: BLE001
        logging.getLogger(__name__).exception("Record creation failed for task %s", task_id)
        tmodel.mark_failed(db, task_id, code="RECORD_CREATE_FAILED",
                           message="识别已完成，但保存时发生服务异常，未生成记录。请将任务号告知管理员。")
        return

    try:
        header = record["record"]
        tmodel.update_identity(
            db, task_id,
            balance_id=header["balance"]["id"],
            weight_set_id=header["weightSet"]["id"],
            operator_identity_status=header.get("operatorIdentityStatus"))
    except Exception:                           # noqa: BLE001
        pass                                    # 台账回写失败不影响已完成记录

    tmodel.mark_completed(db, task_id,
                          record_id=record["record"]["id"])
