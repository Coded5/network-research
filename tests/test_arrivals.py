import hashlib
import json
import math
import unittest
from pathlib import Path

from netsim.scenario import resolve
from netsim.traffic import PRESETS, PROFILES, application_ini, expand, truncated_normal_beta

# sha256 of application_ini(resolve(scenario)) joined by newlines. The legacy `traffic` scenarios were captured before the
# burst arrivals existed; traffic-mix and traffic-profiles were re-pinned when mMTC moved from 100 B to 32 B (M.2412).
GOLDEN = {
    "corridor-crossing.json": "66c48e6a44dc7da779942c42cfc1194d00cbf239b5a04f1bbd365f2ce059477c",
    "interference-pilot.json": "949d1e53429be17796c7810f9db51308a5b0c4d74d535d5b80f9f2f89614db27",
    "obstacle-demo.json": "2a5679799075befab7dde9ec10a3e0d8f6dabd2d7ba48b45646b0b8b807c3297",
    "reference.json": "2868459e72e9389650ff6455fbf245abefdd8b02574fb20f355eb3b18bd7849a",
    "traffic-mix.json": "c9b34ec5c53c74f59017e9872509b178ea44c9837cae71d98a80aeb67c6d8737",
    "traffic-profiles.json": "1af17e5c76ac75aaa8769ccce2b796c12f1f9bf57e2fc11a7c59766b8770e3d6",
}


def scenario_with(group):
    s = json.loads(Path("scenarios/traffic-mix.json").read_text())
    s["ues"] = s["ues"][:4]
    s["traffic_groups"] = [dict(name="g", ue_count=4, start_s=.1, stop_s=9.5, **group)]
    return resolve(s)


class Arrivals(unittest.TestCase):
    def test_existing_scenarios_compile_byte_identically(self):
        for name, digest in GOLDEN.items():
            with self.subTest(name):
                s = resolve(json.loads(Path("scenarios", name).read_text()))
                self.assertEqual(hashlib.sha256("\n".join(application_ini(s)).encode()).hexdigest(), digest)

    def test_presets_expand_and_use_independent_streams(self):
        for name, preset in PRESETS.items():
            with self.subTest(name):
                s = scenario_with(preset)
                config = "\n".join(application_ini(s))
                self.assertEqual(len(expand(s)), 4)
                self.assertIn("num-rngs = 5", config)
                self.assertEqual([f"rng-0 = {i}" in config for i in range(1, 5)], [True] * 4)
                if preset["arrival"] in ("frame", "on_off", "file_session"):
                    self.assertIn("UdpBasicBurst", config)

    def test_frame_expressions(self):
        config = "\n".join(application_ini(scenario_with(PRESETS["XR"])))
        self.assertIn("burstDuration = (max(22, min(67, int(normal(44.6428571429, 4.6875) + 0.5))) - 0.5) * 1e-06s", config)
        self.assertIn("simTime()", config)
        self.assertIn("beta(2.0848", config)
        self.assertNotIn("beta(", "\n".join(application_ini(scenario_with(PRESETS["video"]))))

    def test_jitter_shape_is_close_to_truncated_normal(self):
        a = truncated_normal_beta(.002, .004)
        # Compare CDFs of beta(a, a) on [-4, 4] ms and normal(0, 2 ms) truncated there, by midpoint integration.
        phi = lambda x: .5 * (1 + math.erf(x / 2 ** .5))
        norm = phi(2) - phi(-2)
        n, worst, cdf = 4000, 0, 0
        scale = math.gamma(2 * a) / math.gamma(a) ** 2
        for i in range(n):
            u = (i + .5) / n
            cdf += scale * (u * (1 - u)) ** (a - 1) / n
            worst = max(worst, abs(cdf - (phi((2 * u - 1) * 2) - phi(-2)) / norm))
        self.assertLess(worst, .02)

    def test_random_start_phase_stays_inside_the_window(self):
        # A start phase past stopTime (or equal to it) aborts the whole simulation run, so it must be capped.
        for group in (dict(direction="downlink", payload_bytes=1400, arrival="file_session", file_bytes=14000,
                           reading_mean_s=1),
                      dict(direction="uplink", payload_bytes=100, arrival="on_off", on_mean_s=1, off_mean_s=1.35,
                           interval_s=.02)):
            lines = application_ini(scenario_with(group))
            starts = [line for line in lines if ".startTime" in line]
            self.assertTrue(starts and all(f"min({(9.5 - .1) * (1 - 1e-6):.12g}s" in line for line in starts), starts[:1])

    def test_burst_parameters_that_would_flood_the_event_queue_are_rejected(self):
        base = dict(direction="downlink", payload_bytes=1400, arrival="file_session", file_bytes=14000,
                    reading_mean_s=1)
        for change in (dict(reading_mean_s=1e-9), dict(file_bytes=1400 * 100_001), dict(packet_spacing_s=1e-9)):
            with self.assertRaises(ValueError, msg=change):
                scenario_with(dict(base, **change))
        with self.assertRaises(ValueError):
            scenario_with(dict(direction="downlink", payload_bytes=1400, arrival="frame", frame_rate_hz=5000,
                               frame_bytes=14000))

    def test_validation(self):
        bad = [dict(PRESETS["XR"], bogus=1), dict(PRESETS["XR"], frame_rate_hz=0), dict(PRESETS["XR"], payload_bytes=70000),
               dict(PRESETS["XR"], jitter_bound_s=.01), dict(PRESETS["voice"], packet_process="x"),
               dict(PRESETS["FTP"], file_bytes=10), dict(PROFILES["mMTC"], on_mean_s=1),
               {k: v for k, v in PRESETS["XR"].items() if k != "frame_bytes"},
               {k: v for k, v in PRESETS["voice"].items() if k != "interval_s"}]
        for group in bad:
            with self.subTest(group), self.assertRaises(ValueError):
                scenario_with(group)


if __name__ == "__main__":
    unittest.main()
