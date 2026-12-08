import json
import math
import tempfile
import unittest
from pathlib import Path

from netsim.scenario import ini, resolve
from netsim.topology import (
    CELL_CLASSES,
    TEMPLATES,
    apply_topology,
    derive_x2_links,
    generate_topology,
    list_templates,
)


class Topology(unittest.TestCase):
    def setUp(self):
        self.base = json.loads(Path("scenarios/reference.json").read_text())

    def test_all_templates_generate_valid_scenarios(self):
        self.assertEqual({t["id"] for t in list_templates()}, set(TEMPLATES))
        for template_id in TEMPLATES:
            scenario = apply_topology(self.base, template_id)
            resolved = resolve(scenario)
            self.assertEqual(resolved["topology"]["template"], template_id)
            self.assertGreaterEqual(len(resolved["cells"]), 2)
            self.assertTrue(resolved["x2_links"])

    def test_triangle_3_equilateral_geometry(self):
        generated = generate_topology("triangle-3", {"isd_m": 250.0, "cell_class": "micro"})
        cells = generated["cells"]
        self.assertEqual(len(cells), 3)
        for i in range(3):
            for j in range(i + 1, 3):
                dist = math.dist(cells[i]["position_m"][:2], cells[j]["position_m"][:2])
                self.assertAlmostEqual(dist, 250.0, places=2)
        self.assertEqual(len(generated["x2_links"]), 3)
        self.assertEqual(cells[0]["tx_power_dbm"], CELL_CLASSES["micro"]["tx_power_dbm"])
        self.assertEqual(cells[0]["position_m"][2], CELL_CLASSES["micro"]["height_m"])

    def test_hex_7_geometry(self):
        generated = generate_topology("hex-7", {"isd_m": 500.0, "cell_class": "macro"})
        cells = generated["cells"]
        self.assertEqual(len(cells), 7)
        center = cells[0]["position_m"][:2]
        for outer in cells[1:]:
            self.assertAlmostEqual(math.dist(center, outer["position_m"][:2]), 500.0, places=2)
        for i in range(6):
            a = cells[1 + i]["position_m"][:2]
            b = cells[1 + (i + 1) % 6]["position_m"][:2]
            self.assertAlmostEqual(math.dist(a, b), 500.0, places=2)
        # 6 spokes + 6 ring edges = 12 X2 links
        self.assertEqual(len(generated["x2_links"]), 12)

    def test_realistic_templates_include_layout_overlays(self):
        highway = generate_topology("highway-roadside", {
            "road_length_m": 600.0, "spacing_m": 200.0, "setback_m": 25.0, "staggered": True,
        })
        self.assertEqual(len(highway["cells"]), 4)
        self.assertEqual(len(highway["topology"]["layout"]["roads"]), 1)
        # Verify alternating setback signs around road_y = 100
        ys = [c["position_m"][1] for c in highway["cells"]]
        self.assertEqual(ys, [125.0, 75.0, 125.0, 75.0])

        urban = generate_topology("urban-street-hetnet", {"blocks_x": 2, "blocks_y": 2, "include_micro": True})
        classes = {c["cell_class"] for c in urban["cells"]}
        self.assertEqual(classes, {"macro", "micro"})
        self.assertEqual(len(urban["topology"]["layout"]["buildings"]), 4)
        self.assertTrue(urban["topology"]["layout"]["roads"])

        indoor = generate_topology("indoor-office", {"length_m": 90.0, "width_m": 30.0, "cell_count": 3, "cell_class": "femto"})
        self.assertEqual(len(indoor["cells"]), 3)
        self.assertTrue(all(c["cell_class"] == "femto" for c in indoor["cells"]))
        self.assertEqual(len(indoor["topology"]["layout"]["buildings"]), 2)

    def test_cell_class_defaults_and_ini_compilation(self):
        scenario = apply_topology(self.base, "urban-street-hetnet", {"blocks_x": 1, "blocks_y": 1, "include_micro": True})
        scenario["association"] = "handover"
        resolved = resolve(scenario)
        text = ini(resolved, 17)
        self.assertIn("*.gnb[0].cellularNic.phy.txPower = 46.0dBm", text)
        self.assertIn("*.gnb[0].cellularNic.channelModel[0].antennGainEnB = 15.0dBi", text)
        self.assertIn("antennGainMicro = 5.0dBi", text)

    def test_multicell_triangle_x2_ini_wiring(self):
        scenario = apply_topology(self.base, "triangle-3", {"isd_m": 200.0})
        scenario["association"] = "handover"
        resolved = resolve(scenario)
        text = ini(resolved, 17)
        # 3-cell full triangle: each gNB has 2 X2 apps with matched peer gate and port indices.
        self.assertIn("*.gnb[0].numX2Apps = 2", text)
        self.assertIn("*.gnb[1].numX2Apps = 2", text)
        self.assertIn("*.gnb[2].numX2Apps = 2", text)
        self.assertIn('*.gnb[0].x2App[0].client.connectAddress = "gnb[1]%x2ppp0"', text)
        self.assertIn('*.gnb[0].x2App[1].client.connectAddress = "gnb[2]%x2ppp0"', text)
        self.assertIn('*.gnb[1].x2App[0].client.connectAddress = "gnb[0]%x2ppp0"', text)
        self.assertIn('*.gnb[1].x2App[1].client.connectAddress = "gnb[2]%x2ppp1"', text)
        self.assertIn('*.gnb[2].x2App[0].client.connectAddress = "gnb[0]%x2ppp1"', text)
        self.assertIn('*.gnb[2].x2App[1].client.connectAddress = "gnb[1]%x2ppp1"', text)

    def test_trace_channel_zeroes_builtin_antenna_gains(self):
        from netsim.trace import generate
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scenario = apply_topology(self.base, "two-cell-line", {"cell_class": "macro"})
            csv_path = generate(resolve(scenario), root, 1_000_000_000)
            scenario["channel"] = {"type": "trace", "csv": str(csv_path), "manifest": str(root / "manifest.json")}
            text = ini(resolve(scenario), 17)
            self.assertIn("**.antennGainEnB = 0dBi", text)
            self.assertNotIn("antennGainEnB = 15.0dBi", text)

    def test_validation_rejects_invalid_topology_inputs(self):
        bad_class = json.loads(json.dumps(self.base))
        bad_class["cells"][0]["cell_class"] = "satellite"
        with self.assertRaisesRegex(ValueError, "cell class"):
            resolve(bad_class)

        bad_power = json.loads(json.dumps(self.base))
        bad_power["cells"][0]["tx_power_dbm"] = 99
        with self.assertRaisesRegex(ValueError, "Expected number"):
            resolve(bad_power)

        coincident = json.loads(json.dumps(self.base))
        coincident["cells"][1]["position_m"] = list(coincident["cells"][0]["position_m"])
        with self.assertRaisesRegex(ValueError, "identical 3D coordinates"):
            resolve(coincident)

        self_link = json.loads(json.dumps(self.base))
        self_link["x2_links"] = [["west", "west"]]
        with self.assertRaisesRegex(ValueError, "self-link"):
            resolve(self_link)

        dup_link = json.loads(json.dumps(self.base))
        dup_link["x2_links"] = [["west", "east"], ["east", "west"]]
        with self.assertRaisesRegex(ValueError, "Duplicate X2 link"):
            resolve(dup_link)

        self.assertEqual(derive_x2_links([{"id": "a", "position_m": [0, 0, 10]}]), [])
