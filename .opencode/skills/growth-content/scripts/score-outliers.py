#!/usr/bin/env python3
"""Compute cohort-relative robust z-scores from a local normalized JSON export."""
import argparse
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

REQUIRED = ("content_id", "platform", "cohort", "metric", "unit", "value", "period_start", "period_end", "source")

def fail(message: str) -> None:
    print(f"INVALID: {message}", file=sys.stderr)
    raise SystemExit(1)

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--threshold", type=float, default=None, help="Optional project-defined absolute robust-z cutoff; no default is assumed.")
    args = parser.parse_args()
    if args.threshold is not None and (not math.isfinite(args.threshold) or args.threshold <= 0):
        fail("--threshold must be a finite positive number")
    try:
        payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    except Exception as exc:
        fail(f"cannot read input JSON: {exc}")
    if not isinstance(payload, dict) or not isinstance(payload.get("records"), list):
        fail("root must contain a records array")
    groups = defaultdict(list)
    seen = set()
    for index, row in enumerate(payload["records"]):
        if not isinstance(row, dict): fail(f"records[{index}] must be an object")
        missing = [key for key in REQUIRED if key not in row]
        if missing: fail(f"records[{index}] missing {', '.join(missing)}")
        if not isinstance(row["value"], (int, float)) or isinstance(row["value"], bool) or not math.isfinite(row["value"]):
            fail(f"records[{index}].value must be finite numeric")
        key = (row["platform"], row["cohort"], row["metric"], row["unit"])
        groups[key].append(row)
    scores = []
    for key, rows in groups.items():
        vals = [float(row["value"]) for row in rows]
        median = statistics.median(vals)
        mad = statistics.median([abs(v - median) for v in vals])
        for row in rows:
            robust_z = None if mad == 0 else 0.67448975 * (float(row["value"]) - median) / mad
            candidate = None if args.threshold is None or robust_z is None else abs(robust_z) >= args.threshold
            scores.append({
                "content_id": row["content_id"], "platform": row["platform"], "cohort": row["cohort"],
                "metric": row["metric"], "unit": row["unit"], "value": row["value"],
                "group_size": len(rows), "median": median, "mad": mad,
                "robust_z": robust_z, "candidate": candidate,
                "source": row["source"], "period_start": row["period_start"], "period_end": row["period_end"]
            })
    scores.sort(key=lambda item: (item["platform"], item["cohort"], item["metric"], item["content_id"]))
    output = {"export_id": payload.get("export_id"), "method": "median_mad_robust_z", "threshold": args.threshold, "scores": scores}
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"WROTE {len(scores)} score(s); threshold={'none' if args.threshold is None else args.threshold}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
