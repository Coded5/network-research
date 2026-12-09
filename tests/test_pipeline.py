import csv
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

from netsim.native_input import write_native_trace
from netsim.runner import Runner, TERMINAL
from netsim.scenario import digest, resolve
from netsim.trace import generate


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.scenario = json.loads(Path("scenarios/reference.json").read_text())

    def test_trace_covers_each_pair_and_reciprocity(self):
        source = generate(resolve(self.scenario), self.root, 700_000_000)
        manifest = self.root / "manifest.json"
        self.scenario["channel"] = {"type": "trace", "csv": str(source),
                                    "manifest": str(manifest)}
        scenario = resolve(self.scenario)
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

    def fake(self, name, body):
        program = self.root / name
        program.write_text(f"#!{sys.executable}\nfrom pathlib import Path\n" + body)
        program.chmod(0o755)
        return str(program)

    def test_run_results_retry_and_cancel(self):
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
        self.scenario["metrics"] = ["beam_gain"]
        simulator = self.fake("beam-simulator", '''
import os
assert os.environ["NETWORK_SIM_BEAM"] == "sweep"
assert os.environ["NETWORK_SIM_BEAM_BORESIGHT"] == "0,180"
assert os.environ["NETWORK_SIM_BEAM_CSV"].endswith("beam.csv")
Path("native.sca").write_text("scalar evidence")
Path(os.environ["NETWORK_SIM_BEAM_CSV"]).write_text("125,gnb[0],ue[0],7,24.31\\n")
''')
        export = self.fake("beam-exporter", '''
Path("raw.csv").write_text("type,module,name,value,vectime,vecvalue\\n")
''')
        build = self.root / "build.json"
        config = {"opp_run": simulator, "scavetool": export,
                  "library_paths": [], "ned_paths": [], "libraries": []}
        build.write_text(json.dumps(config))
        with Runner(self.root / "runs", build, workers=1, timeout_s=2) as runner:
            with self.assertRaisesRegex(ValueError, "beam hook"):
                runner.submit(self.scenario)
            config["beam_models"] = True
            build.write_text(json.dumps(config))
            run_id = runner.submit(self.scenario)
            deadline = time.monotonic() + 5
            while runner.status(run_id)["state"] not in TERMINAL:
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.02)
            result = runner.results(run_id)
            self.assertEqual(result["state"], "succeeded", result)
            self.assertEqual(result["attempts"][0]["unavailable_metrics"], [])
            self.assertIn("beam_overhead", result)
