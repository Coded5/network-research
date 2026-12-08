import csv
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

from netsim.native_input import write_native_trace
from netsim.runner import Runner, TERMINAL
from netsim.results import normalize, summarize_traffic
from netsim.scenario import digest, ini, resolve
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

    def traffic_mix(self):
        walker = self.scenario["ues"][0]
        self.scenario["ues"] = [dict(walker, id=f"ue{i}") for i in range(3)]
        self.scenario["traffic"] = [
            {"name": "fast", "profile": "urllc", "ue_count": 1,
             "start_ns": 0, "stop_ns": 1_000_000_000, "deadline_ns": 5_000_000},
            {"name": "sensors", "profile": "mmtc", "ue_count": 2}]
        return resolve(self.scenario)

    def test_traffic_groups_compile_to_flows(self):
        scenario = self.traffic_mix()
        self.assertEqual(resolve(scenario), scenario)
        lines = ini(scenario, 17).splitlines()
        for line in ('*.server.app[0].destAddresses = "ue[0]"',
                     "*.server.app[0].sendInterval = exponential(0.001000000s)",
                     "*.server.app[0].startTime = uniform(0.000000000s, 0.001000000s)",
                     "*.ue[0].app[0].localPort = 3000",
                     '*.ue[2].app[0].destAddresses = "server"', "*.ue[2].app[0].destPort = 3002",
                     # The random start stays inside a window shorter than one interval.
                     "*.ue[2].app[0].startTime = uniform(0.100000000s, 2.000000000s)",
                     '*.server.app[2].typename = "UdpSink"', "*.server.app[2].localPort = 3002",
                     "seed-0-mt = 17"):
            self.assertIn(line, lines)

    def test_both_directions_give_each_ue_two_flows(self):
        walker = self.scenario["ues"][0]
        self.scenario["ues"] = [dict(walker, id=f"ue{i}") for i in range(2)]
        self.scenario["traffic"] = [{"name": "duplex", "ue_count": 1, "direction": "both"},
                                    {"name": "up", "ue_count": 1, "direction": "uplink"}]
        scenario = resolve(self.scenario)
        lines = ini(scenario, 17).splitlines()
        for line in ("*.server.numApps = 3", "*.ue[0].numApps = 2", "*.ue[1].numApps = 1",
                     '*.server.app[0].destAddresses = "ue[0]"', "*.ue[0].app[0].localPort = 3000",
                     '*.ue[0].app[1].destAddresses = "server"', "*.ue[0].app[1].destPort = 3001",
                     "*.server.app[1].localPort = 3001",
                     # The second UE's flow follows both flows of the first.
                     "*.ue[1].app[0].destPort = 3002", "*.server.app[2].localPort = 3002"):
            self.assertIn(line, lines)
        raw = self.root / "raw.csv"
        raw.write_text(
            "type,module,name,value,vectime,vecvalue\n"
            "scalar,Reference.server.app[0],packetSent:count,10,,\n"
            "scalar,Reference.server.app[0],packetReceived:count,0,,\n"
            "scalar,Reference.ue[0].app[0],packetReceived:count,9,,\n"
            "scalar,Reference.ue[0].app[1],packetSent:count,8,,\n"
            "scalar,Reference.ue[0].app[1],packetReceived:count,0,,\n"
            "scalar,Reference.server.app[1],packetReceived:count,7,,\n"
            "scalar,Reference.ue[1].app[0],packetSent:count,6,,\n"
            "scalar,Reference.server.app[2],packetReceived:count,5,,\n")
        metrics = self.root / "metrics.csv"
        normalize(raw, metrics, "run", 17, scenario)
        self.assertEqual([(g["name"], g["direction"], g["packets_sent"], g["packets_received"])
                          for g in summarize_traffic(metrics, scenario)],
                         [("duplex", "downlink", 10, 9), ("duplex", "uplink", 8, 7), ("up", "uplink", 6, 5)])

    def test_paper_arrival_models(self):
        walker = self.scenario["ues"][0]
        self.scenario["ues"] = [dict(walker, id=f"ue{i}") for i in range(3)]
        self.scenario["traffic"] = [
            {"name": "full", "profile": "embb", "ue_count": 1, "arrival": "full_buffer", "deadline_ns": 5},
            # One-shot arrivals ignore the profile's interval, even if it exceeds the run.
            {"name": "burst", "ue_count": 1, "arrival": "beta", "interval_ns": 9_000_000_000},
            {"name": "spread", "ue_count": 1, "arrival": "uniform"}]
        scenario = resolve(self.scenario)
        lines = ini(scenario, 17).splitlines()
        # 1400 B every 155.555 us offers 72 Mbit/s on a 9 MHz carrier.
        for line in ("*.server.app[0].sendInterval = 0.000155555s",
                     "*.server.app[1].startTime = 0.100000000s + 1.900000000s * beta(3, 4)",
                     "*.server.app[1].sendInterval = 1.900000000s",
                     "*.server.app[2].startTime = 0.100000000s + 1.900000000s * uniform(0, 1)"):
            self.assertIn(line, lines)
        raw = self.root / "raw.csv"
        raw.write_text("type,module,name,value,vectime,vecvalue\n"
                       "scalar,Reference.server.app[0],packetSent:count,100,,\n"
                       "scalar,Reference.ue[0].app[0],packetReceived:count,40,,\n"
                       "vector,Reference.ue[0].app[0],endToEndDelay:vector,,0.5,0.4\n")
        metrics = self.root / "metrics.csv"
        normalize(raw, metrics, "run", 17, scenario)
        full = summarize_traffic(metrics, scenario)[0]
        self.assertGreater(full["goodput_bps"], 0)
        for key in ("delivery_ratio", "delay_p50_s", "deadline_success_ratio"):
            self.assertIsNone(full[key])

    def test_scheduler_selection(self):
        self.assertNotIn("schedulingDiscipline", ini(resolve(self.scenario), 17))
        self.scenario["scheduler"] = "pf"
        self.assertIn('**.mac.schedulingDisciplineUl = "PF"', ini(resolve(self.scenario), 17).splitlines())
        self.scenario["scheduler"] = "typo"
        with self.assertRaises(ValueError):
            resolve(self.scenario)

    def test_paper_scenarios_are_valid(self):
        for path in Path("scenarios/papers").glob("*.json"):
            with self.subTest(path=path.name):
                resolve(json.loads(path.read_text()))

    def test_single_traffic_object_covers_every_ue(self):
        self.scenario["traffic"] = {"packet_bytes": 100}
        group, = resolve(self.scenario)["traffic"]
        self.assertEqual((group["ue_count"], group["packet_bytes"], group["interval_ns"]),
                         (1, 100, 20_000_000))
        self.assertEqual(group["arrival"], "periodic")
        config = ini(resolve(self.scenario), 17)
        self.assertIn("*.server.app[0].startTime = 0.100000000s", config.splitlines())
        # A second stream would change the results of existing scenarios.
        self.assertNotIn("num-rngs", config)

    def test_invalid_traffic_is_rejected(self):
        group = {"name": "a", "ue_count": 1}
        for traffic in ([], None, [None], [dict(group, ue_count=2)], [group, group],
                        [dict(group, profile="typo")], [dict(group, profile=[])],
                        [dict(group, direction="sideways")], [dict(group, arrival="bursty")],
                        [dict(group, random_phase=1)], [dict(group, deadline_ns=0)],
                        [dict(group, start_ns=5, stop_ns=5)], [dict(group, interval_ns=0)],
                        [dict(group, extra=1)]):
            self.scenario["traffic"] = traffic
            with self.subTest(traffic=traffic), self.assertRaises(ValueError):
                resolve(self.scenario)

    def test_traffic_summary_follows_direction(self):
        scenario = self.traffic_mix()
        raw = self.root / "raw.csv"
        raw.write_text(
            "type,module,name,value,vectime,vecvalue\n"
            "scalar,Reference.server.app[0],packetSent:count,4,,\n"
            "scalar,Reference.ue[0].app[0],packetReceived:count,3,,\n"
            "vector,Reference.ue[0].app[0],endToEndDelay:vector,,0.1 0.2 0.3,0.004 0.005 0.006\n"
            "scalar,Reference.ue[1].app[0],packetSent:count,2,,\n"
            "scalar,Reference.ue[1].app[0],packetReceived:count,0,,\n"
            "scalar,Reference.server.app[1],packetReceived:count,1,,\n"
            "scalar,Reference.ue[2].app[0],packetSent:count,2,,\n"
            "scalar,Reference.server.app[2],packetReceived:count,2,,\n")
        metrics = self.root / "metrics.csv"
        normalize(raw, metrics, "run", 17, scenario)
        fast, sensors = summarize_traffic(metrics, scenario)
        self.assertEqual((fast["packets_sent"], fast["packets_received"]), (4, 3))
        # Two of four sent packets arrive within 5 ms, including one exactly on it.
        self.assertEqual(fast["deadline_success_ratio"], 0.5)
        self.assertEqual((fast["delay_p50_s"], fast["delay_p99_s"]), (0.005, 0.006))
        self.assertAlmostEqual(fast["goodput_bps"], 3 * 32 * 8)
        self.assertEqual((sensors["packets_sent"], sensors["packets_received"]), (4, 3))
        self.assertIsNone(sensors["delay_p99_s"])
        self.assertIsNone(sensors["deadline_success_ratio"])
