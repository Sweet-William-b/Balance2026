"""一次查询内批量读取判定依据；缓存仅存活于当前请求，不替代实时判定。"""
import json
from collections import defaultdict
from models import records as model


class AssessmentBatch:
    def __init__(self, db, rows):
        live = [r for r in rows if not (r["status"] == "confirmed" and r.get("evaluation_json"))]
        ids = [r["id"] for r in live]
        def index(table, key, values):
            return {r[key]:r for r in model.batch_rows(db, table, key, values)}
        def group(table, key, values, order):
            result = defaultdict(list)
            for r in model.batch_rows(db, table, key, values, order):
                result[r[key]].append(r)
            return result
        self.measurements = group("verification_measurement", "verification_id", ids, "seq")
        for measurements in self.measurements.values():
            for m in measurements:
                m["evidence"] = json.loads(m.pop("evidence_json") or "{}")
        self.extras = index("verification_extra", "verification_id", ids)
        self.runs = group("recognition_run", "verification_id", ids, "created_at DESC")
        self.people = index("user_account", "id", [r["operator_id"] for r in live])
        self.files = index("file_object", "id", [r["video_file_id"] for r in live])
        snapshots = [r["config_snapshot_id"] for r in live]
        self.snapshots = index("config_snapshot", "id", snapshots)
        ranges = group("config_snapshot_range", "snapshot_id", snapshots, "range_index")
        weights = group("config_snapshot_weight", "snapshot_id", snapshots, "nominal_g DESC")
        for ident, snapshot in self.snapshots.items():
            snapshot.update(ranges=ranges[ident], weights=weights[ident])
        self.current = {}
        for kind in ("balance", "weight_set"):
            self.current[kind] = index(kind, "id", [r[kind+"_id"] for r in live])
        self.revisions = group("catalog_revision", "object_id",
            [r[k+"_id"] for r in live for k in ("balance", "weight_set")], "version_no DESC")

    def as_of(self, kind, ident, at):
        row = next((r for r in self.revisions[ident] if r["object_type"] == kind and r["effective_at"] <= at), None)
        return json.loads(row["detail"]) if row else None
