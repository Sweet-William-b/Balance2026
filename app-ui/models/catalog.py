"""台账与受控版本的数据访问。"""
import json
from db import new_id, now_iso


def insert(db, table, values):
    allowed = {"balance", "balance_range", "balance_weight", "weight_set", "weight_item", "catalog_revision"}
    if table not in allowed:
        raise ValueError("Invalid catalogue table")
    columns = list(values)
    db.execute(f"INSERT INTO {table} ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})",
               tuple(values[k] for k in columns))


def balances(db):
    rows = db.query("SELECT * FROM balance ORDER BY serial_no")
    for row in rows:
        row["ranges"] = db.query("SELECT * FROM balance_range WHERE balance_id=? ORDER BY range_index", (row["id"],))
        row["weights"] = db.query("SELECT * FROM balance_weight WHERE balance_id=? ORDER BY nominal_g DESC", (row["id"],))
    return rows


def weight_sets(db):
    rows = db.query("SELECT * FROM weight_set ORDER BY set_no")
    for row in rows:
        row["items"] = db.query("SELECT * FROM weight_item WHERE weight_set_id=? ORDER BY nominal_g DESC", (row["id"],))
    return rows


def save_balance(db, values, ranges, weights, existing=None):
    ident = values["id"]
    if existing:
        columns = [k for k in values if k not in ("id", "created_at", "created_by")]
        db.execute(f"UPDATE balance SET {','.join(k+'=?' for k in columns)} WHERE id=?",
                   tuple(values[k] for k in columns) + (ident,))
        db.execute("DELETE FROM balance_weight WHERE balance_id=?", (ident,))
        db.execute("DELETE FROM balance_range WHERE balance_id=?", (ident,))
    else:
        insert(db, "balance", values)
    for row in ranges:
        insert(db, "balance_range", row)
    for row in weights:
        insert(db, "balance_weight", row)


def save_weight_set(db, values, items, existing=None):
    if existing:
        columns = [k for k in values if k not in ("id", "created_at", "created_by")]
        db.execute(f"UPDATE weight_set SET {','.join(k+'=?' for k in columns)} WHERE id=?",
                   tuple(values[k] for k in columns) + (values["id"],))
        db.execute("DELETE FROM weight_item WHERE weight_set_id=?", (values["id"],))
    else:
        insert(db, "weight_set", values)
    for row in items:
        insert(db, "weight_item", row)


def revision(db, kind, value, actor_id):
    insert(db, "catalog_revision", dict(id=new_id(), object_type=kind, object_id=value["id"],
        version_no=value["config_version"], effective_at=value["effective_at"], captured_at=now_iso(),
        actor_id=actor_id, detail=json.dumps(value, ensure_ascii=False)))


def as_of(db, kind, ident, at):
    row = db.query_one("SELECT detail FROM catalog_revision WHERE object_type=? AND object_id=? AND effective_at<=? ORDER BY version_no DESC LIMIT 1",(kind, ident, at))
    return json.loads(row["detail"]) if row else None


def current_status(db, kind, ident):
    if kind not in ("balance", "weight_set"):
        raise ValueError("Invalid catalogue kind")
    return db.query_one(f"SELECT id,status FROM {kind} WHERE id=?", (ident,))
