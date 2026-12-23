import json
import tempfile
import unittest
from pathlib import Path

from netsim.scenario import resolve
from netsim.traffic_results import summarize


class PassFail(unittest.TestCase):
    def run_group(self, packets, group):
        """packets: list of (send_time, delay or None). One downlink periodic flow."""
        s = json.loads(Path("scenarios/reference.json").read_text())
        s["ues"] = s["ues"][:1]
        s["traffic_groups"] = [dict(name="g", ue_count=1, direction="downlink", payload_bytes=100,
                                    arrival="periodic", interval_s=.01, start_s=0, stop_s=1) | group]
        s = resolve(s)
        sent = " ".join(str(t) for t, _ in packets)
        got = [(t+d, d) for t, d in packets if d is not None]
        lines = [f"vector,Reference.server.app[0],packetSent:vector(packetBytes),,{sent},{' '.join('100' for _ in packets)}"] if packets else []
        if got:
            lines += [f"vector,Reference.ue[0].app[0],packetReceived:vector(packetBytes),,{' '.join(str(a) for a, _ in got)},{' '.join('100' for _ in got)}",
                      f"vector,Reference.ue[0].app[0],endToEndDelay:vector,,{' '.join(str(a) for a, _ in got)},{' '.join(str(b) for _, b in got)}"]
        with tempfile.TemporaryDirectory() as d:
            raw = Path(d)/"raw.csv"
            raw.write_text("type,module,name,value,vectime,vecvalue\n" + "\n".join(lines) + "\n")
            return summarize(raw, s)["classes"][0]

    def test_pass(self):
        c = self.run_group([(.1, .001), (.2, .002)], {"deadline_s": .005,
                           "target": {"delivery_ratio_min": 1, "deadline_success_min": 1, "delay_p99_max_s": .005}})
        self.assertIs(c["pass"], True)
        self.assertEqual([x["pass"] for x in c["checks"]], [True, True, True])
        self.assertEqual(c["target"]["delivery_ratio_min"], 1)

    def test_late_and_lost_both_fail_deadline(self):
        # one on time, one late, one lost, one on time: 2/4 on time but 3/4 delivered
        c = self.run_group([(.1, .001), (.2, .02), (.3, None), (.4, .001)], {"deadline_s": .005,
                           "target": {"delivery_ratio_min": .7, "deadline_success_min": .6}})
        by = {x["name"]: x for x in c["checks"]}
        self.assertEqual(by["delivery_ratio_min"]["observed"], .75)
        self.assertIs(by["delivery_ratio_min"]["pass"], True)
        self.assertEqual(by["deadline_success_min"]["observed"], .5)
        self.assertIs(by["deadline_success_min"]["pass"], False)
        self.assertIs(c["pass"], False)

    def test_delay_p99_fails(self):
        c = self.run_group([(.1, .001), (.2, .05)], {"target": {"delay_p99_max_s": .01}})
        self.assertIs(c["pass"], False)

    def test_no_target(self):
        c = self.run_group([(.1, .001)], {})
        self.assertIsNone(c["target"])
        self.assertEqual(c["checks"], [])
        self.assertIsNone(c["pass"])
        self.assertIsNone(c["evidence_sufficient"])

    def test_no_packets(self):
        c = self.run_group([], {"target": {"delivery_ratio_min": .9}})
        self.assertIsNone(c["checks"][0]["observed"])
        self.assertIsNone(c["checks"][0]["pass"])
        self.assertIsNone(c["pass"])

    def test_evidence(self):
        few = self.run_group([(.1, .001)]*1, {"target": {"delivery_ratio_min": .999}})
        self.assertIs(few["pass"], True)
        self.assertEqual(few["evidence_packets_needed"], 3000)
        self.assertIs(few["evidence_sufficient"], False)
        many = self.run_group([(i/4000, .001) for i in range(3000)], {"target": {"delivery_ratio_min": .999}})
        self.assertIs(many["evidence_sufficient"], True)
        # 3 / (1 - 0.9999) is 30000 exactly; floating point alone would round it up to 30001
        strict = self.run_group([(.1, .001)], {"target": {"delivery_ratio_min": .9999}})
        self.assertEqual(strict["evidence_packets_needed"], 30000)
        # below 0.999 no evidence claim is made
        low = self.run_group([(.1, .001)], {"target": {"delivery_ratio_min": .99}})
        self.assertIsNone(low["evidence_packets_needed"])
        self.assertIsNone(low["evidence_sufficient"])


if __name__ == "__main__":
    unittest.main()
