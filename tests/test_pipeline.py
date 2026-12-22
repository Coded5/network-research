import csv
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

from netsim.coverage import coverage
from netsim.native_input import write_native_trace
from netsim.runner import Runner, TERMINAL
from netsim.scenario import BEAM_METRICS, METRICS, digest, resolve
from netsim.trace import generate, route_hash


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.scenario = json.loads(Path("scenarios/reference.json").read_text())

    def test_trace_covers_each_pair_and_reciprocity(self):
        builtin = resolve(self.scenario)
        self.assertEqual(set(builtin["metrics"]), set(METRICS) - {"received_power", *BEAM_METRICS})
        self.assertEqual(resolve(dict(self.scenario, metrics=[]))["metrics"], [])
        source = generate(builtin, self.root, 700_000_000)
        manifest = self.root / "manifest.json"
        self.scenario["channel"] = {"type": "trace", "csv": str(source),
                                    "manifest": str(manifest)}
        scenario = resolve(self.scenario)
        self.assertEqual(scenario["metrics"], [m for m in METRICS if m not in BEAM_METRICS])
        table = self.root / "native.csv"
        write_native_trace(self.root, scenario, table)
        rows = table.read_text().splitlines()
        self.assertEqual(len(rows), 16)
        self.assertTrue(rows[0].startswith("gnb[0],ue[0],3500000000,0,"))
        self.assertTrue(rows[1].startswith("ue[0],gnb[0],3500000000,0,"))
        self.assertEqual(rows[0].split(",")[-1], rows[1].split(",")[-1])
        # The west cell is 14.22 m from the UE at time zero on a 3.5 GHz carrier.
        self.assertAlmostEqual(float(rows[0].split(",")[-1]), -66.384, delta=0.1)
        source.write_text("\n".join(source.read_text().splitlines()[:-1]) + "\n")
        metadata = json.loads(manifest.read_text())
        metadata["csv_sha256"] = digest(source)
        manifest.write_text(json.dumps(metadata))
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            resolve(self.scenario)

    def test_automatic_channel_defaults_and_obstacle_hash(self):
        resolved = resolve(self.scenario)
        self.assertEqual(resolved["channel"], {"type": "builtin"})
        changed = dict(resolved, obstacles=[{"id": "wall"}])
        self.assertNotEqual(route_hash(resolved), route_hash(changed))
        self.scenario["channel"] = {"type": "friis"}
        automatic = resolve(self.scenario)
        self.assertEqual(automatic["channel"]["interval_ns"], 100_000_000)
        self.assertIn("received_power", automatic["metrics"])
        self.scenario["channel"] = {"type": "obstacle"}
        self.assertEqual(resolve(self.scenario)["channel"]["type"], "obstacle")
        self.scenario["channel"] = {"type": "friis", "csv": "gain.csv"}
        with self.assertRaises(ValueError):
            resolve(self.scenario)

    def fake(self, name, body):
        program = self.root / name
        program.write_text(f"#!{sys.executable}\nfrom pathlib import Path\n" + body)
        program.chmod(0o755)
        return str(program)

    def test_run_results_retry_and_cancel(self):
        self.scenario["metrics"] = ["packets_sent", "packets_received", "packet_delay"]
        simulator = self.fake("simulator", 'Path("native.sca").write_text("scalar evidence")\n')
        export = self.fake("exporter", """
Path("raw.csv").write_text(
    "type,module,name,value,vectime,vecvalue\\n"
    "scalar,Reference.server.app[0],packetSent:count,5,,\\n"
    "scalar,Reference.ue[0].app[0],packetReceived:count,4,,\\n"
    "scalar,Reference.ue[0].udp,packetSent:count,0,,\\n"
    "scalar,Reference.gnb[0].udp,packetReceived:count,4,,\\n"
    "vector,Reference.ue[0].app[0],endToEndDelay:vector,,0.125,0.025\\n"
)
""")
        build = self.root / "build.json"
        config = {"opp_run": simulator, "scavetool": export,
                  "library_paths": [], "ned_paths": [], "libraries": []}
        build.write_text(json.dumps(config))
        with Runner(self.root / "runs", build, workers=1, timeout_s=2) as runner:
            run = runner.submit(self.scenario)

            def finish(run_id):
                deadline = time.monotonic() + 5
                while runner.status(run_id)["state"] not in TERMINAL:
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.02)
                return runner.results(run_id)

            result = finish(run)
            self.assertEqual(result["state"], "succeeded", result)
            self.assertEqual(result["attempts"][0]["unavailable_metrics"], [])
            with (runner.root / run / "17/metrics.csv").open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 3)
            self.assertEqual(rows[-1]["time_ns"], "125000000")
            self.assertEqual(rows[0]["entity_id"], "walker")
            retry = runner.retry(run)
            self.assertEqual(finish(retry)["retry_of"], run)
            config["opp_run"] = self.fake("slow", "import time\ntime.sleep(20)\n")
            build.write_text(json.dumps(config))
            active = runner.submit(self.scenario)
            deadline = time.monotonic() + 2
            while not (runner.root / active / "17/simulation.log").exists():
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.02)
            queued = runner.submit(self.scenario)
            runner.cancel(queued)
            runner.cancel(active)
            self.assertEqual(finish(active)["state"], "cancelled")
            self.assertEqual(finish(queued)["state"], "cancelled")

    def test_obstacle_power_matches_map_and_rejects_stale_trace(self):
        scenario = resolve(json.loads(Path("scenarios/obstacle-demo.json").read_text()))
        source = generate(scenario, self.root, scenario["channel"]["interval_ns"])
        with source.open() as stream:
            first = next(csv.DictReader(stream))
        point = coverage(dict(carrier=scenario["carrier"], cells=scenario["cells"],
                              obstacles=scenario["obstacles"], point_m=scenario["ues"][0]["position_m"]))
        self.assertAlmostEqual(float(first["gain_db"]) + scenario["cells"][0]["tx_power_dbm"],
                               point["power"])
        scenario["channel"] = dict(type="trace", csv=str(source), manifest=str(self.root / "manifest.json"))
        resolve(scenario)
        scenario["obstacles"][0]["absorption"] = .25
        with self.assertRaises(ValueError):
            resolve(scenario)

    def test_automatic_trace_is_hashed_and_retried(self):
        simulator = self.fake("trace-simulator", '''
import os
from pathlib import Path
Path("native.sca").write_text("scalar evidence")
Path(os.environ["NETWORK_SIM_RADIO"]).write_text("0,gnb[0],ue[0],-30,sinr\\n")
''')
        exporter = self.fake("trace-exporter", '''
Path("raw.csv").write_text("type,module,name,value,vectime,vecvalue\\n")
''')
        build = self.root / "trace-build.json"
        build.write_text(json.dumps({
            "opp_run": simulator, "scavetool": exporter, "library_paths": [],
            "ned_paths": [], "libraries": [], "trace_channel": True,
            "interference_models": True,
        }))
        self.scenario["channel"] = {"type": "friis", "interval_ns": 1_000_000_000}
        with Runner(self.root / "trace-runs", build, workers=1, timeout_s=2) as runner:
            run_id = runner.submit(self.scenario)
            deadline = time.monotonic() + 5
            while runner.status(run_id)["state"] not in TERMINAL:
                self.assertLess(time.monotonic(), deadline)
                time.sleep(.02)
            run = runner.root / run_id
            self.assertEqual(runner.status(run_id)["state"], "succeeded")
            stored = json.loads((run / "scenario.json").read_text())
            self.assertEqual(stored["channel"]["type"], "friis")
            self.assertEqual(resolve(stored), stored)
            trace = run / "inputs/propagation/gain.csv"
            self.assertTrue(trace.is_file())
            self.assertEqual(json.loads((run / "inputs.json").read_text())["inputs"][
                "inputs/propagation/gain.csv"], digest(trace))
            retry_id = runner.retry(run_id)
            while runner.status(retry_id)["state"] not in TERMINAL:
                self.assertLess(time.monotonic(), deadline)
                time.sleep(.02)
            self.assertEqual(digest(runner.root / retry_id / "inputs/propagation/gain.csv"), digest(trace))
            self.assertEqual(runner.status(retry_id)["state"], "succeeded")

    def test_obstacle_trace_marks_transmitted_path_as_detected(self):
        self.scenario["obstacles"] = [{
            "shape": "wall", "points_m": [[25, 25], [25, 45]],
            "height_m": 4, "reflectivity": 0, "absorption": .5,
        }]
        self.scenario["channel"] = {
            "type": "obstacle", "interval_ns": 1_000_000_000,
            "depth": 0, "transmission": True,
        }
        scenario = resolve(self.scenario)
        source = generate(scenario, self.root, 1_000_000_000)
        with source.open(newline="") as stream:
            self.assertEqual(next(csv.DictReader(stream))["link_status"], "ok")
        blocked = resolve({
            **self.scenario,
            "channel": {"type": "obstacle", "interval_ns": 1_000_000_000,
                        "depth": 0, "transmission": False},
        })
        source = generate(blocked, self.root / "blocked", 1_000_000_000)
        with source.open(newline="") as stream:
            self.assertEqual(next(csv.DictReader(stream))["link_status"], "no_path")

    def test_interference_selection_and_metrics(self):
        self.assertEqual(resolve(self.scenario)["interference"], {"model": "native"})
        self.scenario["interference"] = {"model": "constant", "constant_w": 0}
        self.scenario["metrics"] = ["interference_power", "data_sinr"]
        simulator = self.fake("radio-simulator", '''
import os
assert os.environ["NETWORK_SIM_INTERFERENCE"] == "constant"
assert os.environ["NETWORK_SIM_CONSTANT_W"] == "0"
assert os.environ["NETWORK_SIM_FADING_SEED"] == "17"
Path("native.sca").write_text("scalar evidence")
Path(os.environ["NETWORK_SIM_INTERFERENCE_CSV"]).write_text("125,gnb[0],ue[0],2,0,4.5\\n")
''')
        export = self.fake("radio-exporter", '''
Path("raw.csv").write_text("type,module,name,value,vectime,vecvalue\\n")
''')
        build = self.root / "build.json"
        config = {"opp_run": simulator, "scavetool": export,
                  "library_paths": [], "ned_paths": [], "libraries": []}
        build.write_text(json.dumps(config))
        with Runner(self.root / "runs", build, workers=1, timeout_s=2) as runner:
            with self.assertRaisesRegex(ValueError, "interference hook"):
                runner.submit(self.scenario)
            config["interference_models"] = True
            build.write_text(json.dumps(config))
            run_id = runner.submit(self.scenario)
            deadline = time.monotonic() + 5
            while runner.status(run_id)["state"] not in TERMINAL:
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.02)
            result = runner.results(run_id)
            self.assertEqual(result["state"], "succeeded", result)
            self.assertEqual(result["attempts"][0]["unavailable_metrics"], [])
            with (runner.root / run_id / "17/metrics.csv").open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual([row["value"] for row in rows], ["0", "4.5"])
            self.assertTrue(all(row["entity_id"] == "walker" and row["peer_id"] == "west" for row in rows))
        for interference in ({"model": "typo"}, {"model": "constant", "constant_w": -1},
                             {"model": "rayleigh", "k_db": 6}):
            self.scenario["interference"] = interference
            with self.assertRaises(ValueError):
                resolve(self.scenario)

    def test_beam_env_and_rejection(self):
        self.scenario["beam"] = {"model": "sweep", "boresight_deg": {"east": 180}}
        self.scenario["channel"] = {"type": "friis", "interval_ns": 1_000_000_000}
        self.scenario["cells"][1]["antenna_gain_dbi"] = 15
        self.scenario["metrics"] = ["beam_gain"]
        simulator = self.fake("beam-simulator", '''
import os
assert os.environ["NETWORK_SIM_BEAM"] == "sweep"
assert os.environ["NETWORK_SIM_BEAM_BORESIGHT"] == "0,180"
assert os.environ["NETWORK_SIM_BEAM_TRACE_GAIN"] == "0,15"
Path(os.environ["NETWORK_SIM_RADIO"]).write_text("0,gnb[0],ue[0],-40,sinr\\n")
assert os.environ["NETWORK_SIM_BEAM_CSV"].endswith("beam.csv")
Path("native.sca").write_text("scalar evidence")
Path(os.environ["NETWORK_SIM_BEAM_CSV"]).write_text("125,gnb[0],ue[0],7,24.31\\n")
''')
        export = self.fake("beam-exporter", '''
Path("raw.csv").write_text("type,module,name,value,vectime,vecvalue\\n")
''')
        build = self.root / "build.json"
        config = {"opp_run": simulator, "scavetool": export,
                  "library_paths": [], "ned_paths": [], "libraries": [], "trace_channel": True}
        with Runner(self.root / "runs", build, workers=1, timeout_s=2) as runner:
            for old in ({}, {"beam_models": True}):
                build.write_text(json.dumps({**config, **old}))
                with self.assertRaisesRegex(ValueError, "beam hook"):
                    runner.submit(self.scenario)
            build.write_text(json.dumps({**config, "beam_models": 2}))
            run_id = runner.submit(self.scenario)
            deadline = time.monotonic() + 5
            while runner.status(run_id)["state"] not in TERMINAL:
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.02)
            result = runner.results(run_id)
            self.assertEqual(result["state"], "succeeded", result)
            self.assertEqual(result["attempts"][0]["unavailable_metrics"], [])
            self.assertIn("beam_overhead", result)
