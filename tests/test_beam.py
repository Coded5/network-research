import csv
import json
import tempfile
import unittest
from pathlib import Path

from netsim.results import normalize
from netsim.scenario import BEAM_METRICS, beam_overhead, ini, resolve
from netsim.trace import generate


class Beam(unittest.TestCase):
    def setUp(self):
        self.ref = json.loads(Path("scenarios/reference.json").read_text())

    def with_beam(self, beam):
        return dict(self.ref, beam=beam)

    def test_default_is_none_and_ini_unchanged(self):
        s = resolve(self.ref)
        self.assertEqual(s["beam"], {"model": "none"})
        self.assertNotIn("antennGainEnB = 0dBi", ini(s, 17))

    def test_defaults(self):
        self.assertEqual(resolve(self.with_beam({"model": "sweep"}))["beam"],
                         {"model": "sweep", "rows": 8, "cols": 8, "beams": 16,
                          "sweep_period_ns": 20_000_000, "boresight_deg": {}})

    def test_validation(self):
        for beam in ({"model": "typo"}, {"model": "none", "rows": 8}, {"model": "sweep", "rows": 0},
                     {"model": "sweep", "beams": 257},
                     {"model": "sweep", "sweep_period_ns": self.ref["duration_ns"] + 1},
                     {"model": "sweep", "boresight_deg": {"nope": 0}},
                     {"model": "sweep", "boresight_deg": {"west": 400}}):
            with self.subTest(beam=beam), self.assertRaises(ValueError):
                resolve(self.with_beam(beam))

    def test_beams_leave_ini_and_generated_trace_unchanged(self):
        # The uplink uses the same antenna gain, so only the downlink hook may replace it.
        self.ref["cells"][0]["antenna_gain_dbi"] = 15
        for channel in ("builtin", "friis"):
            outputs = []
            for model in ("none", "ideal"):
                s = resolve(dict(self.with_beam({"model": model}), channel={"type": channel}))
                with tempfile.TemporaryDirectory() as directory:
                    trace = generate(s, directory, s["duration_ns"]).read_text()
                outputs.append((ini(s, 17), trace))
            with self.subTest(channel=channel):
                self.assertEqual(*outputs)

    def test_default_metrics_follow_beam_model(self):
        self.ref.pop("metrics", None)
        self.assertFalse(BEAM_METRICS.keys() & set(resolve(self.ref)["metrics"]))
        self.assertLessEqual(BEAM_METRICS.keys(), set(resolve(self.with_beam({"model": "ideal"}))["metrics"]))

    def test_overhead(self):
        s = resolve(self.with_beam({"model": "sweep", "rows": 4, "beams": 16, "sweep_period_ns": 20_000_000}))
        self.assertAlmostEqual(beam_overhead(s), 4 * 1280 / 14000, delta=1e-12)
        with self.assertRaisesRegex(ValueError, "sweep_period_ns"):
            resolve(self.with_beam({"model": "sweep", "beams": 64, "sweep_period_ns": 1_000_000}))
        resolve(self.with_beam({"model": "codebook", "beams": 64, "sweep_period_ns": 1_000_000}))

    def test_normalize_reads_beam_csv(self):
        s = resolve(dict(self.with_beam({"model": "sweep"}), metrics=["beam_gain", "beam_index"]))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "raw.csv").write_text("type,module,name,value,vectime,vecvalue\n")
            (root / "beam.csv").write_text("125000000,gnb[0],ue[0],7,24.31\n")
            self.assertEqual(normalize(root / "raw.csv", root / "metrics.csv", "r", 17, s, beam=root / "beam.csv"), [])
            with (root / "metrics.csv").open() as stream:
                rows = [tuple(row.values())[2:8] for row in csv.DictReader(stream)]
        self.assertEqual(rows, [("walker", "west", "beam_gain", "125000000", "24.31", "dB"),
                                ("walker", "west", "beam_index", "125000000", "7", "index")])
