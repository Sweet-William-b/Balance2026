"""草稿、不可变配置快照、文件索引及识别任务的数据访问。"""
import json
from db import new_id, now_iso

TABLES = {"verification", "verification_measurement", "verification_extra", "verification_version",
          "config_snapshot", "config_snapshot_weight", "config_snapshot_range", "file_object", "recognition_run", "verification_correction"}


def insert(db, table, values):
    if table not in TABLES:
        raise ValueError("Invalid record table")
    keys = list(values)
    db.execute(f"INSERT INTO {table} ({','.join(keys)}) VALUES ({','.join('?' for _ in keys)})",
               tuple(values[k] for k in keys))


def update(db, table, ident, values):
    if table not in TABLES:
        raise ValueError("Invalid record table")
    key = "verification_id" if table == "verification_extra" else "id"
    db.execute(f"UPDATE {table} SET {','.join(k+'=?' for k in values)} WHERE {key}=?", tuple(values.values())+(ident,))


def find(db, ident):
    return db.query_one("SELECT * FROM verification WHERE id=?", (ident,))


def measurements(db, ident):
    rows = db.query("SELECT * FROM verification_measurement WHERE verification_id=? ORDER BY seq", (ident,))
    for row in rows:
        row["evidence"] = json.loads(row.pop("evidence_json") or "{}")
    return rows


def extra(db, ident):
    return db.query_one("SELECT * FROM verification_extra WHERE verification_id=?", (ident,)) or {}


def snapshot(db, ident):
    if not ident:
        return None
    row = db.query_one("SELECT * FROM config_snapshot WHERE id=?", (ident,))
    if row:
        row["ranges"] = db.query("SELECT * FROM config_snapshot_range WHERE snapshot_id=? ORDER BY range_index", (ident,))
        row["weights"] = db.query("SELECT * FROM config_snapshot_weight WHERE snapshot_id=? ORDER BY nominal_g DESC", (ident,))
    return row


def query_scope(owner, all_records=False, conditions=(), params=()):
    clauses = list(conditions)
    args = tuple(params)
    if not all_records:
        clauses.insert(0, "v.created_by=?"); args = (owner,) + args
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    return where, args


def query_counts(db, owner, **scope):
    where, args = query_scope(owner, **scope)
    return {r["status"]:r["n"] for r in db.query("SELECT v.status,COUNT(*) AS n FROM verification v "+where+" GROUP BY v.status", args)}


def query_rows(db, owner, **scope):
    where, args = query_scope(owner, **scope)
    return db.query("SELECT v.* FROM verification v "+where+" ORDER BY v.created_at DESC,v.id DESC", args)


def query_options(db, owner, **scope):
    where, args = query_scope(owner, **scope)
    return db.query("SELECT DISTINCT v.balance_id,v.operator_id,u.display_name AS operator_name,"
        "COALESCE(s.balance_serial_no,b.serial_no) AS balance_no FROM verification v "
        "LEFT JOIN balance b ON b.id=v.balance_id LEFT JOIN user_account u ON u.id=v.operator_id "
        "LEFT JOIN config_snapshot s ON s.id=v.config_snapshot_id "+where, args)


def list_records(db, owner, all_records=False, conditions=(), params=(), limit=None, offset=0):
    where, args = query_scope(owner, all_records, conditions, params)
    paging = " LIMIT ? OFFSET ?" if limit is not None else ""
    if limit is not None:
        args += (limit, offset)
    rows = db.query("SELECT v.id,v.record_no,v.status,v.version_no,v.department,v.created_at,v.updated_at,"
        "v.overall_result,v.release_status,v.identity_review_requested_at,v.corrects_id,v.submitted_at,"
        "v.latest_run_id,v.balance_id,v.operator_id,v.verified_on,v.video_started_at,"
        "v.operator_signature_json,u.display_name AS operator_name,COALESCE(s.balance_serial_no,b.serial_no) AS balance_no,"
        "(SELECT COUNT(*) FROM verification_measurement m WHERE m.verification_id=v.id AND m.raw_display_value IS NOT NULL AND m.raw_display_unit IS NOT NULL) AS measured_count,"
        "(SELECT COUNT(*) FROM verification_measurement m WHERE m.verification_id=v.id AND m.reviewed=1) AS reviewed_count "
        "FROM verification v LEFT JOIN balance b ON b.id=v.balance_id LEFT JOIN user_account u ON u.id=v.operator_id "
        "LEFT JOIN config_snapshot s ON s.id=v.config_snapshot_id "+where+" ORDER BY v.created_at DESC,v.id DESC"+paging, args)
    for row in rows:
        signature = row.pop("operator_signature_json")
        if row["status"] == "confirmed" and signature:
            frozen = json.loads(signature)
            row["operator_name"] = (frozen.get("selectedOperator") or frozen).get("display_name") or row["operator_name"]
    return rows


def batch_rows(db, table, key, values, order=""):
    allowed = {("verification", "id"), ("verification_measurement", "verification_id"),
        ("verification_extra", "verification_id"), ("recognition_run", "verification_id"),
        ("config_snapshot", "id"), ("config_snapshot_range", "snapshot_id"),
        ("config_snapshot_weight", "snapshot_id"), ("file_object", "id"), ("user_account", "id"),
        ("balance", "id"), ("weight_set", "id"), ("catalog_revision", "object_id")}
    if (table, key) not in allowed or order not in ("", "seq", "range_index", "nominal_g DESC", "created_at DESC", "version_no DESC"):
        raise ValueError("Invalid batch query")
    values = list(dict.fromkeys(v for v in values if v))
    rows = []
    for start in range(0, len(values), 200):
        chunk = values[start:start+200]
        rows.extend(db.query(f"SELECT * FROM {table} WHERE {key} IN ({','.join('?' for _ in chunk)})"+
            (" ORDER BY "+order if order else ""), tuple(chunk)))
    return rows


def history(db, ident):
    return db.query("SELECT h.id,h.version_no,h.change_type,h.changed_at,h.reason,u.display_name AS actor_name "
                    "FROM verification_version h LEFT JOIN user_account u ON u.id=h.changed_by "
                    "WHERE h.verification_id=? ORDER BY h.changed_at DESC,h.version_no DESC,h.id DESC LIMIT 200", (ident,))


def history_detail(db, ident, version_id):
    return db.query_one("SELECT * FROM verification_version WHERE verification_id=? AND id=?",(ident, version_id))


def had_submission(db, ident):
    return bool(db.scalar("SELECT COUNT(*) FROM verification_version WHERE verification_id=? AND change_type IN ('submit','resubmit')",(ident,)))


def corrections(db, ident=None, pending=False):
    condition,args=("WHERE c.verification_id=?",(ident,)) if ident else ("WHERE c.status='pending'",()) if pending else ("",())
    return db.query("SELECT c.*,v.record_no,u.display_name AS requested_name,r.record_no AS resulting_record_no "
        "FROM verification_correction c JOIN verification v ON v.id=c.verification_id "
        "LEFT JOIN user_account u ON u.id=c.requested_by LEFT JOIN verification r ON r.id=c.resulting_id "
        +condition+" ORDER BY c.requested_at DESC",args)


def correction(db, ident):
    return db.query_one("SELECT * FROM verification_correction WHERE id=?", (ident,))


def related(db, ident):
    return db.query("SELECT id,record_no,status FROM verification WHERE corrects_id=? ORDER BY created_at", (ident,))


def file(db, ident):
    return db.query_one("SELECT * FROM file_object WHERE id=?", (ident,))


def runs(db, record_id):
    return db.query("SELECT * FROM recognition_run WHERE verification_id=? ORDER BY created_at DESC", (record_id,))


def run(db, ident):
    return db.query_one("SELECT * FROM recognition_run WHERE id=?", (ident,))


def latest_run(db, owner):
    return db.query_one("SELECT * FROM recognition_run WHERE owner_id=? ORDER BY created_at DESC LIMIT 1", (owner,))


def recover_runs(db):
    return db.execute("UPDATE recognition_run SET status='interrupted',error=?,finished_at=? WHERE status='running'",
        ("服务中断，任务未完成；原始证据已保留，可重新识别。", now_iso()))


def version(db, record, actor, before, after, reason, kind="edit"):
    insert(db, "verification_version", dict(id=new_id(), verification_id=record["id"], version_no=record["version_no"],
        change_type=kind, changed_at=now_iso(), changed_by=actor["id"], reason=reason,
        before_value=json.dumps(before, ensure_ascii=False, default=str) if before is not None else None,
        after_value=json.dumps(after, ensure_ascii=False, default=str)))
