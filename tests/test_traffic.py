import json
import unittest
from pathlib import Path

from netsim.scenario import ini, resolve
from netsim.traffic import expand, profile_scenario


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
