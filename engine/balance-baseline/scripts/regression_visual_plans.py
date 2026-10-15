"""三段随包视频的视觉计划回归；测试标称值不用于生产台账，也不等同人工准确率验收。"""
import argparse
import csv
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
CASES = {
    "13d9ccc8268f3f6c7d1dfd33e9716159": [100, 20, 2],
    "295ed49aaa4dc37eadf402db4d0b7434": [200, 50, 10],
    "63bb2c36627c4e7efdfa6cf7a85bddec": [100, 20, 2],
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(); args.output.mkdir(parents=True, exist_ok=True)
    reports = []
    for name, weights in CASES.items():
        out = args.output/name; out.mkdir(exist_ok=True)
        plan = out/"test-plan.json"
        plan.write_text(json.dumps({"weights": [{"nominal_g": n, "range_id": None} for n in weights]}), encoding="utf-8")
        command = [sys.executable, "-X", "utf8", str(ROOT/"engine/balance-baseline/main.py"), "--video", str(ROOT/"video"/(name+".mp4")),
                   "--output", str(out), "--device", "cpu", "--skip-asr", "--plan", str(plan)]
        print("START", name, flush=True)
        with (out/"worker.log").open("w", encoding="utf-8") as log:
            subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True, env=os.environ.copy())
        result = json.loads((out/"result.json").read_text(encoding="utf-8"))
        with (out/"timeline.csv").open(encoding="utf-8-sig", newline="") as file:
            timeline = {round(float(r["timestamp"]), 5): r for r in csv.DictReader(file)}
        evidence_errors = []
        for c in result["visual_candidates"]:
            row = timeline.get(round(c["display_reading_timestamp"], 5))
            if not row or row["display_value"] != c["display_value"] or row["unit"] != c["display_unit"]:
                evidence_errors.append(c["candidate_id"])
        rows = result["measurements"]
        matched = sum(r["status"] == "matched" for r in rows)
        report = dict(video=name, testNominalsG=weights, nominalSource="existing baseline fixtures; not controlled F002 configuration",
            matched=matched, expected=9, candidateCount=len(result["visual_candidates"]), evidenceErrors=evidence_errors,
            warnings=result["warnings"], seconds=result["metrics"]["wall_seconds"],
            readings=[dict(group=r["group_index"],value=r.get("display_value"),unit=r.get("display_unit"),offset=r.get("timestamp")) for r in rows])
        report["passed"] = len(rows) == matched == len(result["visual_candidates"]) == 9 and not evidence_errors
        reports.append(report)
        (args.output/"report.json").write_text(json.dumps({"cases": reports, "manualAccuracyAcceptance": False},ensure_ascii=False,indent=2),encoding="utf-8")
        print("DONE", name, matched, "/9", "evidence errors", evidence_errors, flush=True)
    return 0 if all(r["passed"] for r in reports) else 1


if __name__ == "__main__":
    raise SystemExit(main())
