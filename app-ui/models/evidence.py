"""验收修复的数据访问：核对、冻结证据及正式版本。"""
import json
from db import now_iso


def set_context(db, record_id, context, candidates):
    db.execute("UPDATE verification SET frozen_context = ?, visual_candidates = ? WHERE id = ?",
               (json.dumps(context, ensure_ascii=False), json.dumps(candidates, ensure_ascii=False), record_id))


def capture_originals(db, record_id):
    rows = db.query("SELECT * FROM verification_measurement WHERE verification_id = ?", (record_id,))
    for row in rows:
        if row.get("original_json") is None:
            db.execute("UPDATE verification_measurement SET original_json = ? WHERE id = ?",
                       (json.dumps(row, ensure_ascii=False, default=str), row["id"]))


def replace_measurement(db, record_id, seq, values):
    allowed = {"group_index", "repeat_index", "nominal_g", "raw_display_value", "raw_display_unit",
               "decimal_places", "normalized_g", "lower_limit_g", "upper_limit_g", "judgement",
               "measured_at", "video_offset_sec", "reviewed_by", "reviewed_at", "review_note",
               "needs_review", "is_corrected"}
    if not values or set(values) - allowed:
        raise ValueError("invalid measurement columns")
    names = list(values)
    db.execute("UPDATE verification_measurement SET " + ", ".join(f"{n} = ?" for n in names) +
               " WHERE verification_id = ? AND seq = ?", tuple(values[n] for n in names) + (record_id, seq))


def manual_original(db, measurement_id, candidate):
    source = {"source": "visual_candidate" if candidate else "manual_entry", "candidate": candidate}
    db.execute("UPDATE verification_measurement SET original_json = ? WHERE id = ? AND original_json IS NULL",
               (json.dumps(source, ensure_ascii=False), measurement_id))


def canonicalize_partial(db, record_id):
    rows = db.query("SELECT * FROM verification_measurement WHERE verification_id=? ORDER BY seq", (record_id,))
    if not rows or len(rows) >= 9:
        return
    weights = db.query("SELECT w.nominal_g FROM config_snapshot_weight w JOIN config_snapshot s ON s.id=w.snapshot_id WHERE s.verification_id=? ORDER BY w.nominal_g DESC", (record_id,))
    if len(weights) != 3:
        return
    order = {float(w["nominal_g"]): i for i, w in enumerate(weights, 1)}
    assignments = [(row, order.get(float(row["nominal_g"]))) for row in rows]
    if any(group is None or row["repeat_index"] not in (1, 2, 3) for row, group in assignments):
        raise ValueError("旧草稿的砝码槽位无法确认")
    positions = [(group - 1) * 3 + row["repeat_index"] for row, group in assignments]
    if len(set(positions)) != len(positions):
        raise ValueError("旧草稿存在重复测量槽位")
    capture_originals(db, record_id)
    for row in rows:
        db.execute("UPDATE verification_measurement SET seq=seq+100 WHERE id=?", (row["id"],))
    for (row, group), seq in zip(assignments, positions):
        db.execute("UPDATE verification_measurement SET seq=?, group_index=? WHERE id=?", (seq, group, row["id"]))


def claim_version(db, record_id, version, status=None):
    sql = "UPDATE verification SET version_no = version_no + 1, updated_at = ? WHERE id = ? AND version_no = ?"
    args = (now_iso(), record_id, version)
    if status:
        sql += " AND status = ?"
        args += (status,)
    return db.execute(sql, args) == 1


def recall_for_edit(db, record_id):
    db.execute("UPDATE verification SET status='draft', submitted_at=NULL, submitted_by=NULL, "
               "operator_signed_at=NULL, reviewer_id=NULL, reviewer_signed_at=NULL, reviewed_at=NULL, "
               "reviewed_by=NULL, reject_reason=NULL WHERE id=?", (record_id,))


def save_revision(db, record_id, version, payload):
    if db.query_one("SELECT version_no FROM record_revision WHERE verification_id = ? AND version_no = ?",
                    (record_id, version)) is None:
        db.execute("INSERT INTO record_revision (verification_id, version_no, payload, created_at) VALUES (?,?,?,?)",
                   (record_id, version, json.dumps(payload, ensure_ascii=False, default=str), now_iso()))


def revisions(db, record_id):
    return db.query("SELECT version_no, payload, created_at FROM record_revision WHERE verification_id = ? ORDER BY version_no",
                    (record_id,))


def pdfs(db, record_id):
    return db.query("SELECT id, version_no, size_bytes, sha256, created_at FROM file_object WHERE verification_id = ? AND kind = 'pdf' AND version_no IS NOT NULL ORDER BY created_at",
                    (record_id,))


def attach_pdf(db, file_id, record_id, version, path, size, digest, *, notes=None):
    db.execute("INSERT INTO file_object (id, kind, abs_path, rel_path, size_bytes, sha256, mime, verification_id, created_at, version_no, notes) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
               (file_id, "pdf", str(path), f"files/pdf/{path.name}", size, digest, "application/pdf", record_id, now_iso(), version, notes))


def pdf_history(db, *, limit, offset):
    return db.query(
        "SELECT f.id, f.version_no, f.created_at, f.notes, v.record_no, v.verified_on, "
        "b.serial_no AS balance_serial, u.display_name AS operator_name "
        "FROM file_object f JOIN verification v ON v.id = f.verification_id "
        "LEFT JOIN balance b ON b.id = v.balance_id LEFT JOIN user_account u ON u.id = v.operator_id "
        "WHERE f.kind = 'pdf' ORDER BY f.created_at DESC, f.rowid DESC LIMIT ? OFFSET ?", (limit, offset))


def pdf_history_count(db):
    return int(db.scalar("SELECT COUNT(*) FROM file_object WHERE kind = 'pdf' AND verification_id IS NOT NULL"))


def pdf_file(db, file_id):
    return db.query_one("SELECT * FROM file_object WHERE id = ? AND kind = 'pdf'", (file_id,))
