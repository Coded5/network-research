"""Convert a recorded UE mobility run into Propagation Lab scenario snapshots."""

import argparse
import csv
import json
import math
import re
from pathlib import Path


REQUIRED_COLUMNS = {"run_id", "model", "ue_id", "time_s", "x_m", "y_m"}
NODE_ID = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,63}", re.ASCII)
BOUNDARY_TOLERANCE_M = 1e-6


def load_frames(trajectory, run_id=None):
    """Return the run ID, movement model, and device positions by timestamp."""
    frames = {}
    models = set()
    available_runs = set()
    with trajectory.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        columns = reader.fieldnames or []
        if not REQUIRED_COLUMNS.issubset(columns) or len(set(columns)) != len(columns):
            raise ValueError("CSV header is missing mobility columns or contains duplicates")

        for row in reader:
            if None in row or any(row[key] is None for key in columns):
                raise ValueError(f"CSV line {reader.line_num} has an incorrect number of fields")
            row_run = row["run_id"]
            if not row_run.strip():
                raise ValueError(f"CSV line {reader.line_num} has an empty run ID")
            available_runs.add(row_run)
            if run_id is None and len(available_runs) > 1:
                raise ValueError("CSV contains multiple runs. Select one with --run-id.")
            if run_id is not None and row_run != run_id:
                continue

            device = row["ue_id"]
            if not NODE_ID.fullmatch(device):
                raise ValueError(
                    f"CSV line {reader.line_num} has an invalid receiver ID: {device!r}"
                )
            try:
                timestamp, x, y = (float(row[key]) for key in ("time_s", "x_m", "y_m"))
            except ValueError as exc:
                raise ValueError(f"CSV line {reader.line_num} has invalid time or position") from exc
            if timestamp < 0 or not all(map(math.isfinite, (timestamp, x, y))):
                raise ValueError(f"CSV line {reader.line_num} has invalid time or position")

            frame = frames.setdefault(timestamp, {})
            if device in frame:
                raise ValueError(f"Duplicate observation for {device} at t={timestamp:g} s")
            frame[device] = (x, y)
            models.add(row["model"])

    if not frames:
        raise ValueError(
            f"No observations found for run {run_id!r}" if run_id else "CSV has no observations"
        )
    if len(models) != 1 or not next(iter(models)).strip():
        raise ValueError("A run must have one movement model")
    if 0.0 not in frames:
        raise ValueError("A mobility run must begin at 0 seconds")
    devices = frames[0.0].keys()
    if any(frame.keys() != devices for frame in frames.values()):
        raise ValueError("Every timestamp must contain the same receiver IDs")
    return run_id or next(iter(available_runs)), next(iter(models)), frames


def with_moving_receivers(base, positions):
    """Add the trace positions to one scenario, preserving fixed nodes and radio settings."""
    environment = base["environment"]
    width = float(environment["width_m"])
    height = float(environment["height_m"])
    if not all(math.isfinite(value) and value > 0 for value in (width, height)):
        raise ValueError("Scenario dimensions must be finite and positive")
    receiver_height = float(base.get("sampling", {}).get("receiver_height_m", 1.5))
    if not math.isfinite(receiver_height) or not 0 <= receiver_height <= 10_000:
        raise ValueError("Invalid scenario receiver height")
    if not base.get("transmitters"):
        raise ValueError("Scenario must contain at least one transmitter")

    fixed_receivers = base.get("receivers", [])
    if len(fixed_receivers) + len(positions) > 500:
        raise ValueError("Scenario would exceed Propagation Lab's 500 receiver limit")
    occupied_ids = {
        node["id"]
        for category in ("transmitters", "receivers", "obstacles")
        for node in base.get(category, [])
    }
    receivers = list(fixed_receivers)
    for device, (x, y) in sorted(positions.items()):
        if device in occupied_ids:
            raise ValueError(f"Mobile receiver ID already exists in the scenario: {device}")
        tolerance = BOUNDARY_TOLERANCE_M
        if not (-tolerance <= x <= width + tolerance and -tolerance <= y <= height + tolerance):
            raise ValueError(f"Mobile receiver {device} lies outside the scenario area")
        receivers.append({
            "id": device,
            "position": [min(width, max(0.0, x)), min(height, max(0.0, y)), receiver_height],
        })
    return {**base, "receivers": receivers}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trajectory", type=Path, help="General-area mobility CSV")
    parser.add_argument("output_dir", type=Path, help="New directory for the generated scenarios")
    parser.add_argument("--run-id", help="Required when the CSV contains multiple runs")
    parser.add_argument(
        "--time-s", type=float, action="append", help="Recorded timestamp, repeatable. Default: all."
    )
    parser.add_argument(
        "--scenario", type=Path, default=Path(__file__).with_name("general-area-radio.json"),
        help="Base Propagation Lab scenario JSON",
    )
    args = parser.parse_args()

    try:
        run_id, model, frames = load_frames(args.trajectory, args.run_id)
        selected = sorted(frames if args.time_s is None else set(args.time_s))
        base = json.loads(args.scenario.read_text(encoding="utf-8-sig"))
        snapshots = []
        for index, timestamp in enumerate(selected):
            if timestamp not in frames:
                raise ValueError(f"No recorded frame at t={timestamp:g} s")
            scenario = with_moving_receivers(base, frames[timestamp])
            scenario["name"] = f"{model} at t={timestamp:g} s"
            snapshots.append((
                f"frame-{index:04d}.json", json.dumps(scenario, indent=2, allow_nan=False)
            ))

        try:
            args.output_dir.mkdir()
        except FileExistsError as exc:
            raise ValueError(f"Output directory already exists: {args.output_dir}") from exc
        for filename, content in snapshots:
            (args.output_dir / filename).write_text(content + "\n", encoding="utf-8")
    except (ValueError, OSError, TypeError, KeyError) as exc:
        parser.exit(1, f"Error: {exc}\n")
    print(f"Wrote {len(snapshots)} scenarios for {model} (run {run_id}) to {args.output_dir}")


if __name__ == "__main__":
    main()
