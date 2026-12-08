"""Reference suite through the same service interface as ordinary runs."""

import copy
import csv
import statistics
import tempfile
import time
from collections import defaultdict
from pathlib import Path

from .runner import TERMINAL
from .scenario import canonical, resolve
from .trace import generate


def benchmark(runner, scenario, smoke=False):
    baseline = resolve(scenario)
    cases = [("reference", baseline)]
    if not smoke:
        for count in (2, 4):
            case = copy.deepcopy(baseline)
            if case["channel"]["type"] != "builtin":
                break
            template = case["ues"][0]
            case["ues"] += [dict(template, id=f"load-{i}",
                                 serving_cell=case["cells"][i % len(case["cells"])]["id"])
                            for i in range(1, count)]
            if "traffic_groups" in case:
                case["traffic_groups"][-1]["ue_count"] += count - 1
            cases.append((f"load-{count}", case))

    report = []
    submitted = []
    with tempfile.TemporaryDirectory() as directory:
        if baseline["channel"]["type"] == "builtin":
            intervals = (100_000_000,) if smoke else (100_000_000, 50_000_000)
            for interval in intervals:
                trace_dir = Path(directory) / str(interval)
                started = time.monotonic()
                path = generate(baseline, trace_dir, interval)
                case = copy.deepcopy(baseline)
                case["channel"] = {"type": "trace", "csv": str(path),
                                   "manifest": str(trace_dir / "manifest.json")}
                if "received_power" not in case["metrics"]:
                    case["metrics"].append("received_power")
                case_id = f"friis-{interval}ns"
                cases.append((case_id, case))
                report.append({"case": case_id, "trace_generation_s": time.monotonic() - started,
                               "trace_bytes": path.stat().st_size})
        for case_id, case in cases:
            for repeat in range(1 if smoke else 2):
                submitted.append((case_id, repeat, case, runner.submit(case)))

        completed = defaultdict(list)
        for case_id, repeat, case, run_id in submitted:
            while runner.status(run_id)["state"] not in TERMINAL:
                time.sleep(0.1)
            manifest = runner.results(run_id)
            verdict = manifest["state"] == "succeeded"
            canonical_rows = []
            times = []
            for attempt in manifest["attempts"]:
                verdict &= not attempt.get("unavailable_metrics", [])
                if manifest["state"] != "succeeded":
                    continue
                times.append(attempt["simulation_wall_s"])
                path = runner.root / run_id / attempt["directory"] / "metrics.csv"
                counts = defaultdict(dict)
                with path.open(newline="") as stream:
                    for row in csv.DictReader(stream):
                        row.pop("run_id")
                        canonical_rows.append(tuple(row.values()))
                        if row["metric"] in {"packets_sent", "packets_received"}:
                            counts[row["entity_id"], row["direction"]][row["metric"]] = float(row["value"])
                for flow in counts.values():
                    if {"packets_sent", "packets_received"} <= flow.keys():
                        verdict &= 0 < flow["packets_received"] <= flow["packets_sent"]
            signature = sorted(canonical_rows)
            previous = completed[case_id]
            if previous:
                verdict &= previous[0][0] == signature
            previous.append((signature, times))
            report.append({"case": case_id, "repeat": repeat, "run_id": run_id,
                           "passed": bool(verdict), "build": manifest["build"],
                           "duration_ns": case["duration_ns"], "seeds": case["seeds"],
                           "required_metrics": case["metrics"], "attempts": manifest["attempts"]})
        for case_id, runs in completed.items():
            times = [value for _, measures in runs for value in measures]
            if times:
                report.append({"case": case_id, "wall_s_median": statistics.median(times),
                               "wall_s_min": min(times), "wall_s_max": max(times)})
    print(canonical(report), end="")
    return int(any(item.get("passed") is False for item in report))
