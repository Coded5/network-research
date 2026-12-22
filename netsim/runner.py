"""Filesystem-backed batch runner and Python service interface."""

import json
import os
import re
import shutil
import signal
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .results import normalize
from .scenario import INTERFERENCE_METRICS, MODEL, beam_overhead, canonical, digest, ini, resolve

TERMINAL = {"succeeded", "failed", "cancelled"}


def publish(path, value):
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}")
    temporary.write_text(canonical(value))
    temporary.replace(path)


class Runner:
    def __init__(self, root="runs", build="build/native/build.json", *, workers=2, timeout_s=300):
        if workers <= 0 or timeout_s <= 0:
            raise ValueError("Worker count and timeout must be positive")
        self.root = Path(root).resolve()
        self.build_path = Path(build).resolve()
        self.timeout_s = timeout_s
        self.pool = ThreadPoolExecutor(max_workers=workers)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.pool.shutdown()

    def validate(self, scenario):
        return resolve(scenario)

    def _path(self, run_id):
        if not re.fullmatch(r"[0-9a-f]{32}", run_id):
            raise ValueError("Invalid run ID")
        return self.root / run_id

    def submit(self, scenario):
        started = time.monotonic()
        scenario = self.validate(scenario)
        return self._submit(scenario, started)

    def _submit(self, scenario, started, parent=None):
        build = json.loads(self.build_path.read_text())
        if scenario["channel"]["type"] != "builtin" and not build.get("trace_channel"):
            raise ValueError("Resolved build lacks the trace channel patch")
        model = scenario["interference"]["model"]
        observes_interference = INTERFERENCE_METRICS.keys() & set(scenario["metrics"])
        if (model != "native" or observes_interference) and not build.get("interference_models"):
            raise ValueError("Resolved build lacks the interference hook. Run make cpp to rebuild.")
        if scenario["beam"]["model"] != "none" and build.get("beam_models") != 2:
            raise ValueError("Resolved build lacks the current beam hook. Run make cpp to rebuild.")
        run_id = uuid.uuid4().hex
        path = self._path(run_id)
        path.mkdir(parents=True)
        inputs = path / "inputs"
        inputs.mkdir()
        shutil.copyfile(parent / "inputs" / "Reference.ned" if parent else MODEL / "Reference.ned",
                        inputs / "Reference.ned")
        channel_type = scenario["channel"]["type"]
        if channel_type not in ("builtin", "trace"):
            from .trace import generate
            channel = scenario["channel"]
            directory = inputs / "propagation"
            try:
                if parent:
                    directory.mkdir()
                    for filename in ("gain.csv", "manifest.json"):
                        shutil.copyfile(parent / "inputs/propagation" / filename, directory / filename)
                else:
                    generate(scenario, directory, channel["interval_ns"])
            except Exception:
                shutil.rmtree(path)
                raise
        elif channel_type == "trace":
            for key, filename in (("csv", "gain.csv"), ("manifest", "trace.json")):
                source = Path(scenario["channel"][key])
                shutil.copyfile(source, inputs / filename)
                scenario["channel"][key] = f"inputs/{filename}"
            check = json.loads(canonical(scenario))
            for key in ("csv", "manifest"):
                check["channel"][key] = str(path / scenario["channel"][key])
            self.validate(check)
        publish(path / "scenario.json", scenario)
        from .traffic import expand
        publish(path / "flows.json", expand(scenario))
        for seed in scenario["seeds"]:
            attempt = path / str(seed)
            attempt.mkdir()
            if parent:
                shutil.copyfile(parent / str(seed) / "omnetpp.ini", attempt / "omnetpp.ini")
            else:
                (attempt / "omnetpp.ini").write_text(ini(scenario, seed))
        files = [p for p in path.rglob("*") if p.is_file()]
        provenance = {
            "run_id": run_id, "retry_of": parent.name if parent else None,
            "schema_version": scenario["schema_version"], "build": build,
            "seed_mapping": {str(seed): {"seed-set": seed} for seed in scenario["seeds"]},
            "inputs": {str(p.relative_to(path)): digest(p) for p in sorted(files)},
            "preparation_s": time.monotonic() - started,
        }
        publish(path / "inputs.json", provenance)
        publish(path / "status.json", {"run_id": run_id, "state": "queued"})
        self.pool.submit(self._run, path, scenario, provenance)
        return run_id

    def retry(self, run_id):
        started = time.monotonic()
        parent = self._path(run_id)
        status = self.status(run_id)
        if status["state"] not in TERMINAL:
            raise ValueError("Retry requires a terminal run")
        original = json.loads((parent / "inputs.json").read_text())
        for name, expected in original["inputs"].items():
            if digest(parent / name) != expected:
                raise ValueError(f"Original input changed: {name}")
        scenario = json.loads((parent / "scenario.json").read_text())
        scenario.setdefault("interference", {"model": "native"})
        scenario.setdefault("beam", {"model": "none"})
        if scenario["channel"]["type"] == "trace":
            for key in ("csv", "manifest"):
                scenario["channel"][key] = str(parent / scenario["channel"][key])
        return self._submit(scenario, started, parent)

    def status(self, run_id):
        return json.loads((self._path(run_id) / "status.json").read_text())

    def cancel(self, run_id):
        path = self._path(run_id)
        if self.status(run_id)["state"] not in TERMINAL:
            (path / "cancel").touch()
        return self.status(run_id)

    def results(self, run_id):
        path = self._path(run_id)
        if self.status(run_id)["state"] not in TERMINAL:
            raise ValueError("Run is still active")
        return json.loads((path / "manifest.json").read_text())

    def _process(self, args, cwd, log, env, cancelled):
        expiry = time.monotonic() + self.timeout_s
        with log.open("wb") as stream, subprocess.Popen(
            args, cwd=cwd, env=env, stdout=stream, stderr=subprocess.STDOUT,
            start_new_session=True,
        ) as process:
            while (code := process.poll()) is None:
                if cancelled.exists() or time.monotonic() >= expiry:
                    try:
                        os.killpg(process.pid, signal.SIGTERM)
                        process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        pass
                    except ProcessLookupError:
                        pass
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    raise RuntimeError("Cancelled" if cancelled.exists() else "Process timed out")
                time.sleep(0.05)
            if code:
                raise RuntimeError(f"{Path(args[0]).name} exited {code}; see {log.name}")

    def _run(self, path, scenario, manifest):
        cancelled = path / "cancel"
        attempts = manifest["attempts"] = []
        run_id = path.name
        build = manifest["build"]
        state = "failed"
        try:
            if cancelled.exists():
                raise RuntimeError("Cancelled")
            publish(path / "status.json", {"run_id": run_id, "state": "running"})
            env = os.environ.copy()
            env.pop("NETWORK_SIM_TRACE", None)
            env.pop("NETWORK_SIM_RADIO", None)
            for key in ("INTERFERENCE", "INTERFERENCE_CSV", "CONSTANT_W", "RICIAN_K_DB", "FADING_SEED"):
                env.pop(f"NETWORK_SIM_{key}", None)
            interference = scenario["interference"]
            env["NETWORK_SIM_INTERFERENCE"] = interference["model"]
            if interference["model"] == "constant":
                env["NETWORK_SIM_CONSTANT_W"] = str(interference["constant_w"])
            elif interference["model"] == "rician":
                env["NETWORK_SIM_RICIAN_K_DB"] = str(interference["k_db"])
            for key in ("", "_ROWS", "_COLS", "_COUNT", "_PERIOD_NS", "_BORESIGHT", "_TRACE_GAIN", "_CSV"):
                env.pop(f"NETWORK_SIM_BEAM{key}", None)
            beam = scenario["beam"]
            if beam["model"] != "none":
                generated = scenario["channel"]["type"] not in ("builtin", "trace")
                env.update(NETWORK_SIM_BEAM=beam["model"], NETWORK_SIM_BEAM_ROWS=str(beam["rows"]),
                           NETWORK_SIM_BEAM_COLS=str(beam["cols"]), NETWORK_SIM_BEAM_COUNT=str(beam["beams"]),
                           NETWORK_SIM_BEAM_PERIOD_NS=str(beam["sweep_period_ns"]),
                           NETWORK_SIM_BEAM_BORESIGHT=",".join(
                               str(beam["boresight_deg"].get(cell["id"], 0)) for cell in scenario["cells"]),
                           NETWORK_SIM_BEAM_TRACE_GAIN=",".join(
                               str(cell.get("antenna_gain_dbi", 0) if generated else 0) for cell in scenario["cells"]))
                if beam["model"] == "sweep":
                    manifest["beam_overhead"] = beam_overhead(scenario)
            observe = INTERFERENCE_METRICS.keys() & set(scenario["metrics"])
            env[build.get("library_path_env", "LD_LIBRARY_PATH")] = os.pathsep.join(build["library_paths"])
            ned_paths = os.pathsep.join([str(path / "inputs"), *build["ned_paths"]])
            lib_args = [arg for library in build["libraries"] for arg in ("-l", library)]
            for seed in scenario["seeds"]:
                if cancelled.exists():
                    raise RuntimeError("Cancelled")
                attempt = path / str(seed)
                entry = {"seed": seed, "directory": str(seed)}
                attempts.append(entry)
                env["NETWORK_SIM_FADING_SEED"] = str(seed)
                if observe:
                    env["NETWORK_SIM_INTERFERENCE_CSV"] = str(attempt / "interference.csv")
                if beam["model"] != "none":
                    env["NETWORK_SIM_BEAM_CSV"] = str(attempt / "beam.csv")
                if scenario["channel"]["type"] != "builtin":
                    env["NETWORK_SIM_TRACE"] = str(attempt / "native-gain.csv")
                    env["NETWORK_SIM_RADIO"] = str(attempt / "radio.csv")
                    from .native_input import write_native_trace
                    write_native_trace(path, scenario, attempt / "native-gain.csv")
                args = [build["opp_run"], "-u", "Cmdenv", "-n", ned_paths, *lib_args,
                        "-f", "omnetpp.ini", "-c", "General"]
                started = time.monotonic()
                self._process(args, attempt, attempt / "simulation.log", env, cancelled)
                entry["simulation_wall_s"] = time.monotonic() - started
                raw = [name for name in ("native.sca", "native.vec") if (attempt / name).is_file()]
                if "native.sca" not in raw or not (attempt / "native.sca").stat().st_size:
                    raise RuntimeError("Missing native scalar results")
                started = time.monotonic()
                self._process([build["scavetool"], "export", "-F", "CSV-R", "-o", "raw.csv", *raw],
                              attempt, attempt / "export.log", env, cancelled)
                entry["unavailable_metrics"] = normalize(
                    attempt / "raw.csv", attempt / "metrics.csv", run_id, seed, scenario,
                    attempt / "radio.csv", attempt / "interference.csv", attempt / "beam.csv")
                if "traffic_groups" in scenario:
                    from .traffic_results import summarize
                    summary = summarize(attempt / "raw.csv", scenario)
                    publish(attempt / "traffic.json", summary)
                    entry["traffic"] = summary["classes"]
                entry["results_wall_s"] = time.monotonic() - started
                if scenario["channel"]["type"] != "builtin" and not (attempt / "radio.csv").stat().st_size:
                    raise RuntimeError("No radio observations from the trace adapter")
            state = "cancelled" if cancelled.exists() else "succeeded"
        except Exception as error:
            manifest["error"] = str(error)
            if cancelled.exists():
                state = "cancelled"
        manifest["state"] = state
        manifest["outputs"] = {
            str(file.relative_to(path)): digest(file)
            for item in attempts for file in (path / item["directory"]).iterdir() if file.is_file()
        }
        publish(path / "manifest.json", manifest)
        publish(path / "status.json", {"run_id": run_id, "state": state})
