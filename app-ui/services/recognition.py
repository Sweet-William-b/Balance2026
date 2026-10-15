"""将单任务引擎绑定到有所有者的持久化草稿。"""
import hashlib
import json
import math
from pathlib import Path
import job
import picker
from db import data_dir, now_iso, new_id
from models import records as model
from recognition_api import RecognitionResult
from . import records, audit
from .errors import ValidationError, ConflictError, ForbiddenError, NotFoundError


def start(db, actor, body):
    ident = body.get("recordId")
    record = records.owned(db, actor, ident, edit=True) if ident else None
    if record and record.get("corrects_id"):
        raise ConflictError("更正版本沿用原视频证据，请核对修正；如需新视频请另建校验")
    file = model.file(db, record["video_file_id"]) if record and record["video_file_id"] else None
    video = body.get("video")
    if file:
        previous = model.runs(db, ident)
        allowed = {file["abs_path"]} | {r["video_path"] for r in previous}
        if video and str(Path(video).resolve()) not in allowed:
            raise ConflictError("更换视频请新建校验，原草稿与证据会保留")
        video = file["abs_path"]
    if not isinstance(video, str) or not video:
        raise ValidationError("请先选择校验视频")
    try:
        info = picker.probe_video(video)
    except picker.VideoError as exc:
        raise ValidationError(str(exc)) from exc
    max_seconds = body.get("max_seconds")
    if max_seconds is not None:
        if isinstance(max_seconds, bool) or not isinstance(max_seconds, (int, float)) or not math.isfinite(max_seconds) or max_seconds <= 0:
            raise ValidationError("处理时长必须是有效正数")
    skip = body.get("skip_asr", False)
    if not isinstance(skip, bool):
        raise ValidationError("语音选项无效")
    if not record:
        record = model.find(db, records.save(db, actor, {})["id"])
        ident = record["id"]
    plan = records.plan(db, actor, ident)

    def registered(task):
        with db.transaction():
            fresh = records.owned(db, actor, ident, edit=True)
            if fresh["version_no"] != record["version_no"]:
                raise ConflictError("草稿配置已改变，请刷新后再识别")
            if any(r["status"] == "running" for r in model.runs(db, ident)):
                raise ConflictError("该草稿已有识别任务")
            model.insert(db, "recognition_run", dict(id=task.id, verification_id=ident, owner_id=actor["id"],
                status="running", video_path=info["path"], output_dir=str(task.output_dir),
                video_info=json.dumps(info, ensure_ascii=False), created_at=now_iso()))
            model.update(db, "verification", ident, dict(latest_run_id=task.id, updated_at=now_iso()))
            audit.record(db, action="import", actor=actor, target_type="verification", target_id=ident,
                         detail="开始导入识别", after={"runId": task.id})

    def prepare(task):
        if file:
            if not Path(file["abs_path"]).is_file():
                raise RuntimeError("保存的视频证据缺失，请联系管理员恢复")
            task._engine_video = file["abs_path"]
            return
        target = data_dir()/"videos"/(task.id+".mp4")
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_suffix(".part")
        digest = hashlib.sha256()
        with Path(info["path"]).open("rb") as source, partial.open("wb") as output:
            while True:
                if task.stop_requested:
                    raise RuntimeError("视频导入已中止")
                chunk = source.read(1024*1024)
                if not chunk:
                    break
                output.write(chunk); digest.update(chunk)
        partial.replace(target)
        with db.transaction():
            file_id = new_id()
            model.insert(db, "file_object", dict(id=file_id, kind="video", abs_path=str(target.resolve()),
                size_bytes=target.stat().st_size, sha256=digest.hexdigest(), mime="video/mp4",
                verification_id=ident, created_at=now_iso()))
            model.update(db, "verification", ident, dict(video_file_id=file_id))
        task._engine_video = str(target.resolve())
        db.close()

    def completed(task, result):
        with db.transaction():
            model.update(db, "recognition_run", task.id, dict(status="done", finished_at=now_iso()))
            records.import_result(db, actor, ident, result, task.id)

    def finished(task):
        try:
            model.update(db, "recognition_run", task.id, dict(status=task.status, error=task.error, finished_at=now_iso()))
        finally:
            db.close()

    try:
        return job.start(info["path"], max_seconds=max_seconds, skip_asr=skip, duration=info["duration"], video_info=info,
            owner_id=actor["id"], record_id=ident, plan=plan, registered=registered,
            prepare=prepare, complete=completed, finished=finished)
    except RuntimeError as exc:
        raise ConflictError(str(exc)) from exc


def selected(db, actor, run_id=None):
    stored = model.run(db, run_id) if run_id else model.latest_run(db, actor["id"])
    if not stored:
        if run_id:
            raise NotFoundError("识别任务不存在")
        return None, None
    records.owned(db, actor, stored["verification_id"])
    current = job.current()
    return stored, current if current and current.id == stored["id"] else None


def poll(db, actor, run_id, event, stream):
    stored, current = selected(db, actor, run_id)
    if not stored:
        return dict(status="idle", event_total=0, stream_total=0, events=[], stream=[], progress=None,
                    error=None, result_ready=False)
    if current:
        return current.poll(event, stream)
    log = Path(stored["output_dir"])/"job.log"
    lines = log.read_text(encoding="utf-8").splitlines() if log.is_file() else []
    return dict(status=stored["status"], runId=stored["id"], recordId=stored["verification_id"],
        events=[{"raw": line} for line in lines[event:]], event_total=len(lines), stream=[], stream_total=0,
        progress=None, error=stored["error"], result_ready=stored["status"] == "done",
        video=stored["video_path"], video_info=json.loads(stored["video_info"]))


def result(db, actor, run_id=None):
    stored, current = selected(db, actor, run_id)
    if not stored:
        raise NotFoundError("还没有运行过识别")
    if stored["status"] != "done":
        raise ConflictError("本次任务尚未完成，或已中止/失败")
    if not current or current.result is None:
        current = job.Job(stored["video_path"], Path(stored["output_dir"]), video_info=json.loads(stored["video_info"]))
        current.result = RecognitionResult.load(stored["output_dir"])
        current.result.seconds = current.result.metrics.get("wall_seconds", 0)
    payload = current.to_result()
    return {**payload, "recordId": stored["verification_id"], "runId": stored["id"]}


def stop(db, actor, run_id=None):
    stored, current = selected(db, actor, run_id)
    if not stored or not current:
        return False
    if stored["owner_id"] != actor["id"]:
        raise ForbiddenError("只能中止本人发起的识别任务")
    return current.stop()
