import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

from netsim.runner import Runner, TERMINAL
from netsim.traffic_summary import summarize_seeds


def seed_result(**fields):
    return {"classes": [dict(name="a", direction="downlink", **fields)]}


def field(summary, name):
    return summary["classes"][0]["fields"][name]


class Statistics(unittest.TestCase):
    def test_three_seeds_by_hand(self):
        # values 1,2,3: mean 2, s = 1, t(2) = 4.303, half width = 4.303/sqrt(3)
        s = summarize_seeds({s: seed_result(x=v) for s, v in ((1, 1), (2, 2), (3, 3))})
        x = field(s, "x")
        self.assertEqual((x["n"], x["mean"], x["std"], x["min"], x["max"]), (3, 2, 1, 1, 3))
        self.assertAlmostEqual(x["ci95_half_width"], 4.303/3**.5)
        self.assertEqual(s["seeds"], [1, 2, 3])
        self.assertEqual(s["classes"][0]["n_seeds"], 3)

    def test_one_seed_has_no_interval(self):
        x = field(summarize_seeds({5: seed_result(x=7)}), "x")
        self.assertEqual((x["mean"], x["std"], x["ci95_half_width"]), (7, None, None))

    def test_missing_and_null_are_skipped_and_counted(self):
        s = summarize_seeds({1: seed_result(x=1, y=None), 2: seed_result(x=3), 3: seed_result(x=None, y=None)})
        x = field(s, "x")
        self.assertEqual((x["n"], x["n_missing"], x["mean"]), (2, 1, 2))
        self.assertEqual(field(s, "y"), {"n": 0, "n_missing": 3})

    def test_booleans_are_pass_fraction(self):
        s = summarize_seeds({1: seed_result(ok=True), 2: seed_result(ok=False), 3: seed_result(ok=True), 4: seed_result(ok=True)})
        self.assertEqual(field(s, "ok")["pass_fraction"], .75)
        self.assertNotIn("mean", field(s, "ok"))

    def test_large_n_uses_normal_quantile(self):
        values = list(range(40))
        x = field(summarize_seeds({i: seed_result(x=v) for i, v in enumerate(values)}), "x")
        self.assertAlmostEqual(x["ci95_half_width"], 1.96*x["std"]/40**.5)

    def test_classes_matched_by_name_and_direction(self):
        a = {"classes": [dict(name="a", direction="uplink", x=1), dict(name="a", direction="downlink", x=2)]}
        s = summarize_seeds({1: a, 2: a})
        self.assertEqual([(c["direction"], c["fields"]["x"]["mean"]) for c in s["classes"]],
                         [("uplink", 1), ("downlink", 2)])


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.scenario = json.loads(Path("scenarios/traffic-mix.json").read_text())
        self.scenario.update(duration_ns=2_000_000_000, seeds=[17, 18, 19], metrics=["packets_sent"])
        for group in self.scenario["traffic_groups"]:
            group["stop_s"] = 1.5

    def fake(self, name, body):
        program = self.root / name
        program.write_text(f"#!{sys.executable}\nfrom pathlib import Path\n" + body)
        program.chmod(0o755)
        return str(program)

    def run_all(self, fail=None, **options):
        simulator = self.fake("simulator", f"""
import sys
if Path.cwd().name == {fail!r}:
    sys.exit(3)
Path("native.sca").write_text("scalar evidence")
""")
        # embb flow 0 sends and receives seed-14 packets, 3, 4 and 5 for seeds 17, 18 and 19.
        export = self.fake("exporter", """
n = int(Path.cwd().name) - 14
times = " ".join(str(.2 + .1*i) for i in range(n))
rx = " ".join(str(.21 + .1*i) for i in range(n))
Path("raw.csv").write_text(
    "type,module,name,value,vectime,vecvalue\\n"
    f"vector,Reference.server.app[0],packetSent:vector(packetBytes),,{times},{' '.join(['1400']*n)}\\n"
    f"vector,Reference.ue[0].app[0],packetReceived:vector(packetBytes),,{rx},{' '.join(['1400']*n)}\\n"
    f"vector,Reference.ue[0].app[0],endToEndDelay:vector,,{rx},{' '.join(['0.01']*n)}\\n")
""")
        build = self.root / "build.json"
        build.write_text(json.dumps({"opp_run": simulator, "scavetool": export,
                                     "library_paths": [], "ned_paths": [], "libraries": []}))
        runner = Runner(self.root / "runs", build, workers=1, timeout_s=5, **options)
        self.addCleanup(runner.__exit__)
        run = runner.submit(self.scenario)
        deadline = time.monotonic() + 10
        while runner.status(run)["state"] not in TERMINAL:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)
        return runner, run

    def test_summary_written_before_manifest_and_retried(self):
        runner, run = self.run_all(seed_workers=3)
        manifest = runner.results(run)
        self.assertEqual(manifest["state"], "succeeded", manifest)
        path = runner.root / run / "traffic_summary.json"
        self.assertIn("traffic_summary.json", manifest["outputs"])
        summary = json.loads(path.read_text())
        self.assertEqual(summary["seeds"], [17, 18, 19])
        embb = next(c for c in summary["classes"] if c["name"] == "embb")
        sent = embb["fields"]["packets_sent"]
        # only flow 0 has data, so class totals are 3, 4 and 5: mean 4, s = 1
        self.assertEqual((sent["mean"], sent["std"], sent["min"], sent["max"]), (4, 1, 3, 5))
        self.assertAlmostEqual(sent["ci95_half_width"], 4.303/3**.5)
        self.assertEqual(embb["fields"]["delivery_ratio"]["mean"], 1)
        self.assertEqual(embb["fields"]["deadline_success_ratio"]["n"], 0)
        retry = runner.retry(run)
        deadline = time.monotonic() + 10
        while runner.status(retry)["state"] not in TERMINAL:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)
        self.assertTrue((runner.root / retry / "traffic_summary.json").is_file())

    def test_failed_seed_writes_no_summary(self):
        runner, run = self.run_all(fail="18")
        self.assertEqual(runner.results(run)["state"], "failed")
        self.assertFalse((runner.root / run / "traffic_summary.json").exists())
        self.assertNotIn("traffic_summary.json", runner.results(run)["outputs"])


if __name__ == "__main__":
    unittest.main()
