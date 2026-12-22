"""Command-line entry points for simulation and propagation."""

import argparse
import json
import sys
import time
from pathlib import Path

from .runner import Runner, TERMINAL
from .scenario import canonical, resolve
from .trace import generate


def load(path):
    path = Path(path).resolve()
    s = json.loads(path.read_text())
    if s.get("channel", {}).get("type") == "trace":
        for key in ("csv", "manifest"):
            s["channel"][key] = str(path.parent / s["channel"][key])
    return s


def wait(runner, run_id):
    while runner.status(run_id)["state"] not in TERMINAL:
        time.sleep(0.1)
    return runner.results(run_id)


def main():
    parser = argparse.ArgumentParser(prog="network-sim")
    parser.add_argument("--root", default="runs")
    parser.add_argument("--build", default="build/native/build.json")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--timeout-s", type=float, default=300)
    parser.add_argument("--seed-workers", type=int, default=1,
                        help="simulate this many seeds of one run at the same time (default 1)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("gui").add_argument("--port", type=int, default=8765)
    for name in ("validate", "run", "trace", "benchmark"):
        sub.add_parser(name).add_argument("scenario")
    profile = sub.add_parser("traffic-scenario")
    profile.add_argument("scenario")
    profile.add_argument("output", type=Path)
    profile.add_argument("--ues", type=int, default=10)
    profile.add_argument("--arrival", choices=["periodic", "poisson"], default="poisson")
    profile.add_argument("--high-load", action="store_true")
    topo = sub.add_parser("topology-scenario")
    topo.add_argument("scenario")
    topo.add_argument("output", type=Path)
    topo.add_argument("--template", required=True)
    topo.add_argument("--param", action="append", default=[], help="key=value template parameter")
    trace = sub.choices["trace"]
    trace.add_argument("output", type=Path)
    trace.add_argument("--scene", type=Path)
    trace.add_argument("--interval-ns", type=int)
    trace.add_argument("--seed", type=int, default=17)
    trace.add_argument("--depth", type=int)
    trace.add_argument("--samples", type=int, default=100000)
    for effect in ("reflection", "transmission", "diffuse", "diffraction"):
        trace.add_argument(f"--{effect}", action="store_true")
    sub.choices["benchmark"].add_argument("--smoke", action="store_true")
    for name in ("status", "cancel", "results", "retry"):
        sub.add_parser(name).add_argument("run_id")
    args = parser.parse_args()
    try:
        if args.command == "traffic-scenario":
            from .traffic import profile_scenario
            scenario = resolve(profile_scenario(load(args.scenario), args.ues,
                                                arrival=args.arrival, high_load=args.high_load))
            args.output.write_text(canonical(scenario))
            return 0
        if args.command == "topology-scenario":
            from .topology import apply_topology
            params = {}
            for item in args.param:
                if "=" not in item:
                    raise ValueError(f"Expected key=value parameter, got {item!r}")
                key, raw = item.split("=", 1)
                try:
                    params[key] = json.loads(raw)
                except json.JSONDecodeError:
                    params[key] = raw
            scenario = resolve(apply_topology(load(args.scenario), args.template, params))
            args.output.write_text(canonical(scenario))
            return 0
        if args.command == "validate":
            print(canonical(resolve(load(args.scenario))), end="")
            return 0
        if args.command == "trace":
            s = load(args.scenario)
            if s.get("channel", {}).get("type") == "trace":
                del s["channel"]
            scenario = resolve(s)
            interval = args.interval_ns if args.interval_ns is not None else scenario["channel"].get("interval_ns", 100_000_000)
            path = generate(scenario, args.output, interval, args.scene,
                            seed=args.seed, depth=args.depth, samples=args.samples,
                            reflection=args.reflection, transmission=args.transmission or None,
                            diffuse=args.diffuse, diffraction=args.diffraction)
            print(path)
            return 0
        with Runner(args.root, args.build, workers=args.workers, timeout_s=args.timeout_s,
                    seed_workers=args.seed_workers) as runner:
            if args.command == "gui":
                from .gui import serve
                serve(runner, args.port)
                return 0
            if args.command == "benchmark":
                from .benchmark import benchmark
                return benchmark(runner, load(args.scenario), args.smoke)
            if args.command in {"run", "retry"}:
                run_id = (runner.submit(load(args.scenario)) if args.command == "run"
                          else runner.retry(args.run_id))
                print(run_id, file=sys.stderr, flush=True)
                try:
                    value = wait(runner, run_id)
                except KeyboardInterrupt:
                    runner.cancel(run_id)
                    value = wait(runner, run_id)
                print(canonical(value), end="")
                return 0 if value["state"] == "succeeded" else 1
            print(canonical(getattr(runner, args.command)(args.run_id)), end="")
            return 0
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        print(f"network-sim: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
