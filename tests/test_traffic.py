import csv
import json
import re
import tempfile
import unittest
from pathlib import Path

from netsim.results import export_filter, normalize
from netsim.scenario import ini, resolve
from netsim.traffic import expand, profile_scenario
from netsim.traffic_results import summarize


class Traffic(unittest.TestCase):
    def setUp(self):
        self.template = json.loads(Path("scenarios/reference.json").read_text())

    def test_mix_directions_and_streams(self):
        for total, expected in [(10,[2,2,6]),(100,[5,5,90]),(200,[10,10,180]),(500,[25,25,450])]:
            s = resolve(profile_scenario(self.template, total))
            self.assertEqual([g["ue_count"] for g in s["traffic_groups"]], expected)
            self.assertEqual(len({f["port"] for f in expand(s)}), total)
        s = resolve(profile_scenario(self.template, 10, arrival="poisson"))
        config = ini(s, 17)
        self.assertIn('*.ue[4].app[0].destAddresses = "server"', config)
        self.assertIn('*.server.app[4].typename = "UdpSink"', config)
        self.assertIn('exponential(2s)', config)
        self.assertIn('*.ue[4].app[0].rng-0 = 5', config)

    def test_reject_invalid_groups(self):
        s = profile_scenario(self.template, 10)
        s["traffic_groups"][0]["ue_count"] = 3
        with self.assertRaises(ValueError):
            resolve(s)
        s = profile_scenario(self.template, 10)
        s["traffic_groups"][0]["interval_s"] = 0
        with self.assertRaises(ValueError):
            resolve(s)

    def groups(self, *groups):
        walker = self.template["ues"][0]
        self.template["ues"] = [dict(walker, id=f"ue{i}") for i in range(len(groups))]
        self.template["traffic_groups"] = [
            dict(name=f"g{i}", ue_count=1, direction="downlink", payload_bytes=1000, arrival="periodic",
                 interval_s=.02, start_s=0, stop_s=1) | group for i, group in enumerate(groups)]
        return resolve(self.template)

    def export(self, text):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        raw = Path(directory.name) / "raw.csv"
        raw.write_text("type,module,name,value,vectime,vecvalue\n" + text)
        return raw

    def test_both_directions_give_each_ue_two_flows(self):
        s = self.groups({"direction": "both"}, {"direction": "uplink"})
        lines = ini(s, 17).splitlines()
        for line in ("*.server.numApps = 3", "*.ue[0].numApps = 2", "*.ue[1].numApps = 1", "num-rngs = 4",
                     '*.server.app[0].destAddresses = "ue[0]"', "*.ue[0].app[0].localPort = 5000",
                     '*.ue[0].app[1].destAddresses = "server"', "*.server.app[1].localPort = 5001",
                     # The second UE's flow follows both flows of the first.
                     "*.ue[1].app[0].destPort = 5002", "*.server.app[2].localPort = 5002"):
            self.assertIn(line, lines)
        raw = self.export(
            "scalar,Reference.server.app[0],packetSent:count,2,,\n"
            "scalar,Reference.ue[0].app[1],packetSent:count,1,,\n"
            "scalar,Reference.ue[0].app[1],packetReceived:count,0,,\n"
            "scalar,Reference.server.app[1],packetReceived:count,1,,\n"
            "vector,Reference.server.app[0],packetSent:vector(packetBytes),,0.1 0.2,1000 1000\n"
            "vector,Reference.ue[0].app[1],packetSent:vector(packetBytes),,0.5,1000\n"
            "vector,Reference.server.app[1],packetReceived:vector(packetBytes),,0.51,1000\n"
            "vector,Reference.server.app[1],endToEndDelay:vector,,0.51,0.01\n")
        # The downlink receives nothing, so OMNeT++ records no vector for it.
        self.assertEqual([(c["name"], c["direction"], c["packets_sent"], c["packets_received"])
                          for c in summarize(raw, s)["classes"]],
                         [("g0", "downlink", 2, 0), ("g0", "uplink", 1, 1), ("g1", "uplink", 0, 0)])
        metrics = raw.with_name("metrics.csv")
        normalize(raw, metrics, "run", 17, s)
        with metrics.open(newline="") as stream:
            rows = [(r["entity_id"], r["metric"], r["direction"], r["value"]) for r in csv.DictReader(stream)]
        self.assertEqual(rows[:3], [("ue0", "packets_sent", "downlink", "2"), ("ue0", "packets_sent", "uplink", "1"),
                                    ("ue0", "packets_received", "uplink", "1")])

    def test_groups_can_name_their_ues(self):
        s = self.groups({}, {}, {})
        a, b = s["traffic_groups"][0], s["traffic_groups"][1]
        raw = json.loads(json.dumps(self.template))
        groups = [dict(raw["traffic_groups"][0], name="a", ue_count=2, ue_ids=["ue2", "ue0"], direction="uplink"),
                  dict(raw["traffic_groups"][1], name="b", ue_count=1, ue_ids=["ue1"])]
        raw["traffic_groups"] = groups
        flows = expand(resolve(raw))
        self.assertEqual([(f["name"], f["ue_id"], f["ue_index"], f["direction"]) for f in flows],
                         [("a", "ue2", 2, "uplink"), ("a", "ue0", 0, "uplink"), ("b", "ue1", 1, "downlink")])
        self.assertIn("*.ue[2].app[0].typename = \"UdpBasicApp\"", ini(resolve(raw), 17))
        for change in (lambda g: g[1].update(ue_ids=["ue2"]),         # claimed twice
                       lambda g: g[1].update(ue_ids=["nobody"]),      # unknown UE
                       lambda g: g[0].update(ue_count=3),             # count mismatch
                       lambda g: g[1].pop("ue_ids"),                  # mixed naming
                       lambda g: g[0].update(ue_ids=["ue2", "ue2"]),  # repeated
                       ):
            bad = json.loads(json.dumps(raw))
            change(bad["traffic_groups"])
            with self.assertRaises(ValueError):
                resolve(bad)
        # Named groups may leave UEs without traffic. Their apps are simply not created.
        idle = json.loads(json.dumps(raw))
        idle["traffic_groups"][0].update(ue_count=1, ue_ids=["ue2"])
        self.assertEqual([f["ue_id"] for f in expand(resolve(idle))], ["ue2", "ue1"])
        self.assertNotIn("*.ue[0].numApps", ini(resolve(idle), 17))
        # Positional groups still have to cover every UE.
        short = json.loads(json.dumps(raw))
        for group in short["traffic_groups"]:
            del group["ue_ids"]
        short["traffic_groups"][0]["ue_count"] = 1
        with self.assertRaises(ValueError):
            resolve(short)

    def test_group_targets_are_validated(self):
        self.groups({}, {}, {})
        raw = json.loads(json.dumps(self.template))
        raw["traffic_groups"][0]["deadline_s"] = 0.01
        raw["traffic_groups"][0]["target"] = {"delivery_ratio_min": 0.99, "deadline_success_min": 0.999, "delay_p99_max_s": 0.01}
        self.assertEqual(expand(resolve(raw))[0]["target"]["delivery_ratio_min"], 0.99)
        for bad in ({}, {"nope": 1}, {"delivery_ratio_min": 1.5}, {"delay_p99_max_s": 0}, [1]):
            raw["traffic_groups"][0]["target"] = bad
            with self.assertRaises(ValueError, msg=bad):
                resolve(raw)
        del raw["traffic_groups"][0]["deadline_s"]
        raw["traffic_groups"][0]["target"] = {"deadline_success_min": 0.9}
        with self.assertRaises(ValueError):
            resolve(raw)

    def test_packet_size_distributions(self):
        uniform = {"distribution": "uniform", "min_bytes": 200, "max_bytes": 2000}
        normal = {"distribution": "normal", "stddev_bytes": 105, "min_bytes": 500, "max_bytes": 1500}
        s = self.groups({"payload_bytes": 1100, "size": uniform}, {"payload_bytes": 1000, "size": normal}, {})
        lines = ini(s, 17).splitlines()
        self.assertIn("*.server.app[0].messageLength = intuniform(200, 2000) * 1B", lines)
        self.assertIn("*.server.app[1].messageLength = max(500, min(1500, int(normal(1000, 105) + 0.5))) * 1B", lines)
        self.assertIn("*.server.app[2].messageLength = 1000B", lines)
        for bad in ({"distribution": "pareto"}, dict(uniform, stddev_bytes=1), dict(normal, stddev_bytes=0),
                    dict(uniform, min_bytes=1200), dict(uniform, max_bytes=100), {"distribution": "normal"},
                    dict(uniform, max_bytes=70000)):
            raw = json.loads(json.dumps(self.template))
            raw["traffic_groups"][0] |= {"payload_bytes": 1100, "size": bad}
            with self.assertRaises(ValueError, msg=bad):
                resolve(raw)

    def test_only_the_vectors_that_are_read_are_recorded(self):
        lines = ini(self.groups({}), 17).splitlines()
        self.assertEqual(lines.count("**.vector-recording = false"), 1)
        self.assertNotIn("**.vector-recording = true", lines)
        # OMNeT++ uses the first matching entry, so the catch-all must follow the specific ones.
        self.assertLess(lines.index("**.endToEndDelay:vector.vector-recording = true"),
                        lines.index("**.vector-recording = false"))

    def test_export_filter_selects_only_statistics_that_are_read(self):
        s = self.groups({})
        names = set(re.findall(r'name =~ "([^"]+)"', export_filter(s)))
        self.assertLessEqual({"packetSent:count", "packetReceived:count", "endToEndDelay:vector",
                              "packetSent:vector(packetBytes)", "packetReceived:vector(packetBytes)"}, names)
        legacy = dict(s)
        del legacy["traffic_groups"]
        self.assertNotIn("packetSent:vector(packetBytes)", export_filter(legacy))

    def test_numerology_sets_slot_length_and_resource_block_count(self):
        s = self.groups({})
        self.assertIn("*.carrierAggregation.componentCarrier[0].numerologyIndex = 0", ini(s, 17).splitlines())
        self.assertNotIn("numerology_index", s["carrier"])
        raw = json.loads(json.dumps(s))
        raw["carrier"].update(numerology_index=2, bandwidth_hz=8_640_000)
        lines = ini(resolve(raw), 17).splitlines()
        # 8.64 MHz is 48 resource blocks at 15 kHz spacing and 12 at 60 kHz.
        for line in ("*.carrierAggregation.componentCarrier[0].numerologyIndex = 2",
                     "*.carrierAggregation.componentCarrier[0].numBands = 12"):
            self.assertIn(line, lines)
        for bad in (3, -1, True):
            raw["carrier"]["numerology_index"] = bad
            with self.assertRaises(ValueError):
                resolve(raw)
        raw["carrier"].update(numerology_index=2, bandwidth_hz=8_640_000 + 180_000)
        with self.assertRaises(ValueError):
            resolve(raw)

    def test_full_buffer_and_one_shot_arrivals(self):
        s = self.groups({"arrival": "full_buffer", "payload_bytes": 1400, "deadline_s": 1},
                        {"arrival": "beta"}, {"arrival": "uniform"})
        lines = ini(s, 17).splitlines()
        # 1400 B every 155.6 us offers 72 Mbit/s on a 9 MHz carrier.
        for line in ("*.server.app[0].sendInterval = 0.000155555555556s",
                     "*.server.app[1].startTime = 0s + 1s * beta(3, 4)", "*.server.app[1].sendInterval = 1s",
                     "*.server.app[2].startTime = 0s + uniform(0s, 1s)", "*.server.app[2].sendInterval = 1s"):
            self.assertIn(line, lines)
        raw = self.export(
            "vector,Reference.server.app[0],packetSent:vector(packetBytes),,0.1 0.2,1400 1400\n"
            "vector,Reference.ue[0].app[0],packetReceived:vector(packetBytes),,0.15,1400\n"
            "vector,Reference.ue[0].app[0],endToEndDelay:vector,,0.15,0.05\n")
        full = summarize(raw, s)["classes"][0]
        self.assertEqual(full["goodput_bps"], 11200)
        for key in ("delivery_ratio", "delay_p50_s", "deadline_success_ratio"):
            self.assertIsNone(full[key])

    def test_interval_is_required_only_when_used(self):
        s = self.groups({"arrival": "beta"})
        del s["traffic_groups"][0]["interval_s"]
        resolve(s)
        s["traffic_groups"][0]["arrival"] = "poisson"
        with self.assertRaises(ValueError):
            resolve(s)

    def test_scheduler_selection(self):
        self.assertNotIn("schedulingDiscipline", ini(resolve(self.template), 17))
        self.template["scheduler"] = "pf"
        self.assertIn('**.mac.schedulingDisciplineUl = "PF"', ini(resolve(self.template), 17).splitlines())
        self.template["scheduler"] = "typo"
        with self.assertRaises(ValueError):
            resolve(self.template)

    def test_traffic_scenarios_are_valid(self):
        for path in [*Path("scenarios/papers").glob("*.json"), Path("scenarios/traffic-mix.json")]:
            with self.subTest(path=path.name):
                self.assertIn("traffic_groups", resolve(json.loads(path.read_text())))
